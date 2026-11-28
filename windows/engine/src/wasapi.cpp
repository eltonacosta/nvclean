// SPDX-License-Identifier: GPL-3.0-or-later
#include "windows.hpp"
#include "clock_thread.hpp"
#include <avrt.h>
#include <ks.h>
#include <ksmedia.h>
#include <algorithm>
#include <chrono>
#include <memory>

namespace nv {
namespace {
Fault fault_of(const Error&e){
    if(e.code=="E_DEVICE_DISCONNECTED"||e.code=="E_CABLE_MISSING")return Fault::disconnected;
    if(e.code=="E_ACCESS_DENIED")return Fault::access;
    if(e.code=="E_DEVICE_BUSY")return Fault::busy;
    if(e.code=="E_FORMAT_UNSUPPORTED")return Fault::format;
    if(e.code=="E_CLOCK_ADJUST_UNSUPPORTED")return Fault::clock;
    if(e.code=="E_DLL_MISSING")return Fault::dll;
    if(e.code=="E_DLL_INVALID")return Fault::dll_invalid;
    if(e.code=="E_RNNOISE_ABI")return Fault::abi;
    if(e.code=="E_AUDIO_STALL")return Fault::stall;
    if(e.code=="E_TIMEOUT")return Fault::timeout;
    if(e.code=="E_BUSY")return Fault::mutex_busy;
    return Fault::internal;
}
class Notifications final:public IMMNotificationClient {
    std::atomic<ULONG> refs_{1};
    HANDLE wake_;
public:
    std::atomic<bool> dirty{false};
    explicit Notifications(HANDLE wake):wake_(wake){}
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID id,void**p)override{
        if(!p)return E_POINTER;
        *p=nullptr;
        if(id==__uuidof(IUnknown)||id==__uuidof(IMMNotificationClient)){*p=static_cast<IMMNotificationClient*>(this);AddRef();return S_OK;}return E_NOINTERFACE;
    }
    ULONG STDMETHODCALLTYPE AddRef()override{return ++refs_;}
    ULONG STDMETHODCALLTYPE Release()override{auto n=--refs_;if(!n)delete this;return n;}
    void signal(){dirty.store(true,std::memory_order_release);SetEvent(wake_);}
    HRESULT STDMETHODCALLTYPE OnDeviceStateChanged(LPCWSTR,DWORD)override{signal();return S_OK;}
    HRESULT STDMETHODCALLTYPE OnDeviceAdded(LPCWSTR)override{signal();return S_OK;}
    HRESULT STDMETHODCALLTYPE OnDeviceRemoved(LPCWSTR)override{signal();return S_OK;}
    HRESULT STDMETHODCALLTYPE OnDefaultDeviceChanged(EDataFlow,ERole,LPCWSTR)override{return S_OK;}
    HRESULT STDMETHODCALLTYPE OnPropertyValueChanged(LPCWSTR,const PROPERTYKEY)override{signal();return S_OK;}
};
struct Mmcss {
    HANDLE h=nullptr;
    void enable(){if(!h){DWORD index=0;h=AvSetMmThreadCharacteristicsW(L"Audio",&index);}}
    void disable(){if(h){AvRevertMmThreadCharacteristics(h);h=nullptr;}}
    ~Mmcss(){disable();}
};
struct ClockAdapter {
    IAudioClockAdjustment*borrowed;
    HANDLE failure_wake;
    void initialize(){check(CoInitializeEx(nullptr,COINIT_MULTITHREADED),"Initialize clock control MTA");}
    void uninitialize()noexcept{CoUninitialize();}
    std::int32_t set_rate(double rate){return static_cast<std::int32_t>(borrowed->SetSampleRate(static_cast<float>(rate)));}
    void notify_failure()noexcept{SetEvent(failure_wake);}
};
class Session {
    Mmcss priority_;
    ComPtr<IMMDeviceEnumerator> enumerator_;
    ComPtr<IMMDevice> mic_,output_;
    ComPtr<IAudioClient> capture_,render_;
    ComPtr<IAudioCaptureClient> reader_;
    ComPtr<IAudioRenderClient> writer_;
    ComPtr<IAudioClockAdjustment> adjustment_;
    std::unique_ptr<ClockThread<ClockAdapter>>clock_thread_;
    Handle capture_event_,render_event_,mutex_;
    bool owns_mutex_=false;
    std::unique_ptr<Rnnoise> library_;
    std::unique_ptr<Dsp> dsp_;
    Fifo fifo_;
    ClockControl clock_;
    std::array<float,960> input_{},processed_{};
    unsigned fill_=0,input_channels_=0,output_channels_=0,render_capacity_=0;
    bool started_capture_=false,started_render_=false,primed_=false,first_packet_=true,reset_needed_=false;
    HANDLE quit_=nullptr;
    CleanupDeadline&cleanup_;
    std::chrono::steady_clock::time_point last_capture_,last_render_,last_control_;
    std::chrono::steady_clock::time_point pressure_since_{},last_pressure_{};
    Telemetry telemetry_;
    std::chrono::steady_clock::time_point clock_request_time_{};
    std::uint64_t clock_heartbeat_=0;
    void start_clock(){
        clock_thread_=std::make_unique<ClockThread<ClockAdapter>>(ClockAdapter{adjustment_.get(),render_event_.get()});
        auto deadline=std::chrono::steady_clock::now()+std::chrono::milliseconds(500);
        while(!clock_thread_->ready()){
            if(WaitForSingleObject(quit_,1)==WAIT_OBJECT_0||std::chrono::steady_clock::now()>=deadline)throw Error("E_TIMEOUT","Clock startup nominal rate was not confirmed");
        }
        if(clock_thread_->failed())throw Error("E_CLOCK_ADJUST_UNSUPPORTED","Clock MTA/nominal sample rate failed",false,clock_thread_->hresult(),true);
        clock_request_time_=std::chrono::steady_clock::now();clock_heartbeat_=clock_thread_->heartbeat();
    }
    void join_clock(){
        if(clock_thread_&&(!cleanup_.remaining(500)||!clock_thread_->join_for(cleanup_.remaining(500)))){TerminateProcess(GetCurrentProcess(),1);std::abort();}
        clock_thread_.reset();
    }
    void initialize_client(IMMDevice*dev,ComPtr<IAudioClient>& client,unsigned channels,DWORD flags,HANDLE event,unsigned&mix_rate){
        check(dev->Activate(__uuidof(IAudioClient),CLSCTX_INPROC_SERVER,nullptr,reinterpret_cast<void**>(client.put())),"Activate selected audio client");
        WAVEFORMATEX* mix=nullptr;check(client->GetMixFormat(&mix),"Read selected device mix format");
        mix_rate=mix->nSamplesPerSec;CoTaskMemFree(mix);
        WAVEFORMATEXTENSIBLE fmt{};
        fmt.Format.wFormatTag=WAVE_FORMAT_EXTENSIBLE;fmt.Format.nChannels=static_cast<WORD>(channels);
        fmt.Format.nSamplesPerSec=rate;fmt.Format.wBitsPerSample=32;fmt.Format.nBlockAlign=static_cast<WORD>(channels*4);
        fmt.Format.nAvgBytesPerSec=rate*fmt.Format.nBlockAlign;fmt.Format.cbSize=22;
        fmt.Samples.wValidBitsPerSample=32;fmt.dwChannelMask=channels==1?SPEAKER_FRONT_CENTER:(SPEAKER_FRONT_LEFT|SPEAKER_FRONT_RIGHT);
        // KSDATAFORMAT_SUBTYPE_IEEE_FLOAT, spelled locally to avoid SDK GUID
        // definition/link order differences between MSVC and MinGW archives.
        fmt.SubFormat={0x00000003,0x0000,0x0010,{0x80,0x00,0x00,0xaa,0x00,0x38,0x9b,0x71}};
        // Always 48 kHz client; Windows performs explicit shared-mode conversion.
        check(client->Initialize(AUDCLNT_SHAREMODE_SHARED,flags|AUDCLNT_STREAMFLAGS_EVENTCALLBACK|AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM|AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY,
            200000,0,&fmt.Format,nullptr),"Initialize 48 kHz shared float32 stream");
        check(client->SetEventHandle(event),"Set WASAPI callback event");
    }
    void reset_pipeline(bool discontinuity){
        if(clock_thread_)clock_thread_->request_stop();
        // Streams paused before RNNoise state recreation; no allocations in packet loop.
        if(started_capture_){check(capture_->Stop(),"Pause capture for DSP reset");started_capture_=false;}
        if(started_render_){check(render_->Stop(),"Pause render for DSP reset");started_render_=false;}
        priority_.disable();join_clock();
        check(capture_->Reset(),"Reset capture queue");check(render_->Reset(),"Reset render queue");
        fifo_.reset(output_channels_);fill_=0;primed_=false;first_packet_=true;input_.fill(0);processed_.fill(0);clock_.reset();
        dsp_->reset();
        start_clock(); // New generation, nominal confirmed outside MMCSS/packet loop.
        if(discontinuity)++telemetry_.discontinuities;
        check(capture_->Start(),"Resume capture after DSP reset");started_capture_=true;
        check(render_->Start(),"Resume render after DSP reset");started_render_=true;
        last_capture_=last_render_=last_control_=std::chrono::steady_clock::now();
        priority_.enable();telemetry_.mmcss_unavailable=!priority_.h;
    }
    void pressure(){
        auto now=std::chrono::steady_clock::now();
        if(pressure_since_==std::chrono::steady_clock::time_point{}||now-last_pressure_>std::chrono::seconds(1))pressure_since_=now;
        last_pressure_=now;
        if(now-pressure_since_>std::chrono::seconds(5))throw Error("E_AUDIO_STALL","Persistent FIFO pressure; reconnect is required");
    }
public:
    Session(const AudioCommand&cmd,HANDLE quit,CleanupDeadline&cleanup):quit_(quit),cleanup_(cleanup){
        try{
            auto ds=enumerate();auto mid=utf8(cmd.mic.data()),oid=utf8(cmd.output.data());validate_pair(ds,mid,oid);
            for(auto&d:ds){if(d.id==mid&&d.flow=="capture")input_channels_=d.channels;if(d.id==oid&&d.flow=="render")output_channels_=d.channels;}
            auto name=user_mutex_name();mutex_.reset(CreateMutexW(nullptr,FALSE,name.c_str()));
            if(!mutex_.get())throw Error("E_INTERNAL","Cannot create per-user audio mutex");
            DWORD acquired=WaitForSingleObject(mutex_.get(),0);
            if(acquired!=WAIT_OBJECT_0&&acquired!=WAIT_ABANDONED)throw Error("E_BUSY","Another engine is using audio for this user");
            owns_mutex_=true;
            library_=std::make_unique<Rnnoise>();auto calibration=calibrate(*library_);
            dsp_=std::make_unique<Dsp>(*library_,input_channels_,output_channels_,calibration.delay);dsp_->target(cmd.mix);
            check(CoCreateInstance(__uuidof(MMDeviceEnumerator),nullptr,CLSCTX_INPROC_SERVER,__uuidof(IMMDeviceEnumerator),reinterpret_cast<void**>(enumerator_.put())),"Create endpoint enumerator");
            check(enumerator_->GetDevice(cmd.mic.data(),mic_.put()),"Resolve selected microphone");
            check(enumerator_->GetDevice(cmd.output.data(),output_.put()),"Resolve selected cable input");
            capture_event_.reset(CreateEventW(nullptr,FALSE,FALSE,nullptr));render_event_.reset(CreateEventW(nullptr,FALSE,FALSE,nullptr));
            if(!capture_event_.get()||!render_event_.get())throw Error("E_INTERNAL","Cannot create WASAPI events");
            initialize_client(mic_.get(),capture_,input_channels_,0,capture_event_.get(),telemetry_.capture_rate);
            initialize_client(output_.get(),render_,output_channels_,AUDCLNT_STREAMFLAGS_RATEADJUST,render_event_.get(),telemetry_.render_rate);
            HRESULT hr=render_->GetService(__uuidof(IAudioClockAdjustment),reinterpret_cast<void**>(adjustment_.put()));
            if(FAILED(hr))throw Error("E_CLOCK_ADJUST_UNSUPPORTED","Render clock adjustment is required",false,static_cast<std::int32_t>(hr),true);
            start_clock();
            check(capture_->GetService(__uuidof(IAudioCaptureClient),reinterpret_cast<void**>(reader_.put())),"Get capture buffer service");
            check(render_->GetService(__uuidof(IAudioRenderClient),reinterpret_cast<void**>(writer_.put())),"Get render buffer service");
            check(render_->GetBufferSize(&render_capacity_),"Read render buffer capacity");
            if(render_capacity_>4800)throw Error("E_FORMAT_UNSUPPORTED","Render buffer exceeds 100 ms hard ceiling");
            fifo_.reset(output_channels_);telemetry_.channels=output_channels_;telemetry_.delay=calibration.delay;
            check(render_->Start(),"Start cable render stream");started_render_=true;
            check(capture_->Start(),"Start selected microphone stream");started_capture_=true;
            last_capture_=last_render_=last_control_=std::chrono::steady_clock::now();
            // Start() alone is not evidence of a functioning stream. Confirm one
            // callback from each explicit endpoint before publishing available.
            bool seen_capture=false,seen_render=false;
            auto deadline=std::chrono::steady_clock::now()+std::chrono::seconds(2);
            HANDLE events[]={quit,render_event_.get(),capture_event_.get()};
            while(!(seen_capture&&seen_render)){
                DWORD event=WaitForMultipleObjects(3,events,FALSE,50);
                if(event==WAIT_OBJECT_0)throw Error("E_TIMEOUT","Audio start cancelled");
                if(event==WAIT_FAILED)throw Error("E_INTERNAL","Audio start event wait failed");
                if(event==WAIT_OBJECT_0+1){render();seen_render=true;}
                if(event==WAIT_OBJECT_0+2){capture();seen_capture=true;}
                if(std::chrono::steady_clock::now()>=deadline)throw Error("E_AUDIO_STALL","Selected streams did not produce startup callbacks");
            }
            telemetry_.running=true;
            priority_.enable();telemetry_.mmcss_unavailable=!priority_.h;
        }catch(...){close();throw;}
    }
    ~Session(){close();}
    void close()noexcept{
        if(clock_thread_)clock_thread_->request_stop(); // Invalidate generation first.
        if(started_capture_&&capture_.get())capture_->Stop();
        if(started_render_&&render_.get())render_->Stop();
        started_capture_=started_render_=false;
        priority_.disable();
        // Stream stop precedes waiting. The borrowed service remains owned here.
        join_clock(); // Join confirmed before COM service/client Release.
        if(capture_.get())capture_->Reset();
        if(render_.get())render_->Reset();
        dsp_.reset();library_.reset();fifo_.reset(1);input_.fill(0);processed_.fill(0);fill_=0;
        if(owns_mutex_){ReleaseMutex(mutex_.get());owns_mutex_=false;}
    }
    HANDLE capture_event()const{return capture_event_.get();}
    HANDLE render_event()const{return render_event_.get();}
    void target(double x){dsp_->target(x);}
    void verify_devices(){DWORD a=0,b=0;check(mic_->GetState(&a),"Read microphone state");check(output_->GetState(&b),"Read cable state");if(a!=DEVICE_STATE_ACTIVE||b!=DEVICE_STATE_ACTIVE)throw Error("E_DEVICE_DISCONNECTED","Selected audio endpoint was removed",true);}
    void capture(){
        UINT32 next=0;check(reader_->GetNextPacketSize(&next),"Read capture packet size");
        while(next){
            BYTE*bytes=nullptr;UINT32 n=0;DWORD flags=0;
            check(reader_->GetBuffer(&bytes,&n,&flags,nullptr,nullptr),"Get capture packet");
            // WASAPI may mark the first packet after Start/Reset discontinuous.
            // The pipeline is already empty then; resetting again would loop forever.
            bool reset=!first_packet_&&(flags&AUDCLNT_BUFFERFLAGS_DATA_DISCONTINUITY)!=0;
            first_packet_=false;
            bool bad=false,overflow=false;
            if(!reset){
                const float*data=reinterpret_cast<const float*>(bytes);
                for(unsigned i=0;i<n&&!bad&&!overflow;++i){
                    for(unsigned c=0;c<input_channels_;++c){float x=(flags&AUDCLNT_BUFFERFLAGS_SILENT)?0:data[i*input_channels_+c];input_[fill_*input_channels_+c]=x;}
                    if(++fill_==frame){fill_=0;if(!dsp_->process(input_.data(),processed_.data()))bad=true;else if(!fifo_.push(processed_.data(),frame))overflow=true;}
                }
            }
            check(reader_->ReleaseBuffer(n),"Release capture packet");last_capture_=std::chrono::steady_clock::now();
            if(bad)throw Error("E_AUDIO_STALL","Non-finite DSP/input: output silenced and streams stopped");
            if(reset||overflow){if(overflow){++telemetry_.overruns;pressure();}reset_needed_=true;return;}
            check(reader_->GetNextPacketSize(&next),"Read next capture packet");
        }
    }
    void render(){
        UINT32 padding=0;check(render_->GetCurrentPadding(&padding),"Read render padding");
        if(padding>render_capacity_)throw Error("E_INTERNAL","Invalid render padding");
        auto n=render_capacity_-padding;if(!n)return;
        BYTE*bytes=nullptr;check(writer_->GetBuffer(n,&bytes),"Get render buffer");
        if(!primed_&&fifo_.size()>=960)primed_=true;
        unsigned read=0;
        if(primed_)read=fifo_.pop(reinterpret_cast<float*>(bytes),n);
        else std::fill(reinterpret_cast<float*>(bytes),reinterpret_cast<float*>(bytes)+n*output_channels_,0);
        check(writer_->ReleaseBuffer(n,read?0:AUDCLNT_BUFFERFLAGS_SILENT),"Release render buffer");
        if(primed_&&read<n){++telemetry_.underruns;primed_=false;pressure();}
        last_render_=std::chrono::steady_clock::now();
    }
    void tick(){
        if(reset_needed_)return;
        auto now=std::chrono::steady_clock::now();
        if(now-last_capture_>std::chrono::seconds(2)||now-last_render_>std::chrono::seconds(2))throw Error("E_AUDIO_STALL","Audio callback stalled for two seconds",true);
        double dt=std::chrono::duration<double>(now-last_control_).count();
        if(clock_thread_->failed())throw Error("E_CLOCK_ADJUST_UNSUPPORTED","Render clock control failed",false,clock_thread_->hresult(),true);
        if(clock_thread_->heartbeat()!=clock_heartbeat_){clock_request_time_=now;clock_heartbeat_=clock_thread_->heartbeat();}
        else if(now-clock_request_time_>std::chrono::milliseconds(500))throw Error("E_TIMEOUT","Clock control did not confirm sample rate within deadline");
        if(dt>=0.05&&primed_){
            auto ppm=clock_.update(fifo_.size(),std::min(dt,0.5));
            clock_thread_->request(ppm);
            last_control_=now;
        }
        telemetry_.ppm=clock_thread_->applied();telemetry_.queued_ms=1000.0*fifo_.size()/rate;
    }
    Telemetry telemetry()const{return telemetry_;}
    void lifecycle(){if(reset_needed_){reset_needed_=false;reset_pipeline(true);}}
};
}
Error telemetry_error(const Telemetry&t){
    const char*code="E_INTERNAL",*message="Audio worker failed";bool retry=false;
    switch(t.fault){
    case Fault::disconnected:code="E_DEVICE_DISCONNECTED";message="Selected audio endpoint disconnected";retry=true;break;
    case Fault::access:code="E_ACCESS_DENIED";message="Windows denied microphone/audio access";break;
    case Fault::busy:code="E_DEVICE_BUSY";message="Selected audio endpoint is busy";retry=true;break;
    case Fault::format:code="E_FORMAT_UNSUPPORTED";message="48 kHz float32 shared format is not supported";break;
    case Fault::clock:code="E_CLOCK_ADJUST_UNSUPPORTED";message="Render clock adjustment is unavailable";break;
    case Fault::dll:code="E_DLL_MISSING";message="Packaged RNNoise DLL is missing";break;
    case Fault::dll_invalid:code="E_DLL_INVALID";message="Packaged RNNoise DLL/dependencies could not be loaded";break;
    case Fault::abi:code="E_RNNOISE_ABI";message="RNNoise DLL/fixture validation failed";break;
    case Fault::stall:code="E_AUDIO_STALL";message="Audio stalled or produced non-finite samples; explicit reconnect is required";break;
    case Fault::timeout:code="E_TIMEOUT";message="Clock/audio lifecycle exceeded its deadline";break;
    case Fault::mutex_busy:code="E_BUSY";message="Another engine owns audio for this user";retry=true;break;
    default:break;
    }
    return Error(code,message,retry,static_cast<std::int32_t>(t.hr),FAILED(t.hr));
}
AudioWorker::AudioWorker():wake_(CreateEventW(nullptr,FALSE,FALSE,nullptr)),quit_(CreateEventW(nullptr,TRUE,FALSE,nullptr)),stopped_(CreateEventW(nullptr,TRUE,FALSE,nullptr)){
    if(!wake_.get()||!quit_.get()||!stopped_.get())throw Error("E_INTERNAL","Cannot create worker events");
    thread_=std::thread([this]{run();SetEvent(stopped_.get());});
    supervisor_=std::thread([this]{while(supervised_){if(cleanup_.expired()){TerminateProcess(GetCurrentProcess(),1);std::abort();}Sleep(1);}});
}
AudioWorker::~AudioWorker(){shutdown();supervised_=false;if(supervisor_.joinable())supervisor_.join();}
bool AudioWorker::submit(const AudioCommand&c){if(cancellation_requested()||!commands_.push(c))return false;SetEvent(wake_.get());return true;}
void AudioWorker::shutdown(){request_shutdown();if(thread_.joinable()){auto remaining=cleanup_remaining();if(!remaining||!wait_stopped(remaining)){TerminateProcess(GetCurrentProcess(),1);std::abort();}thread_.join();}}
void AudioWorker::run()noexcept{
    Telemetry last;
    std::uint64_t sequence=0;
    try{
        Apartment apartment;
        ComPtr<IMMDeviceEnumerator> en;
        check(CoCreateInstance(__uuidof(MMDeviceEnumerator),nullptr,CLSCTX_INPROC_SERVER,__uuidof(IMMDeviceEnumerator),reinterpret_cast<void**>(en.put())),"Create notification enumerator");
        ComPtr<IMMNotificationClient> notification;
        auto* observer=new Notifications(wake_.get());*notification.put()=observer;
        check(en->RegisterEndpointNotificationCallback(observer),"Register endpoint notifications");
        struct Unregister {IMMDeviceEnumerator*e;IMMNotificationClient*n;~Unregister(){e->UnregisterEndpointNotificationCallback(n);}} unregister{en.get(),observer};
        std::unique_ptr<Session> session;
        auto report=[&](Telemetry t,bool ack){
            t.sequence=++sequence;t.ack=ack;
            if(!reports_.publish(t,ack||t.fault!=Fault::none)){
                if(ack||t.fault!=Fault::none){t.ack=false;t.running=false;if(t.fault==Fault::none)t.fault=Fault::internal;reports_.terminal(t);request_shutdown();}
                // Only metrics may be coalesced/dropped on pressure.
            }
        };
        auto next_report=std::chrono::steady_clock::now();
        auto next_verify=next_report;
        for(;;){
            if(WaitForSingleObject(quit_.get(),0)==WAIT_OBJECT_0)break;
            AudioCommand command;
            while(commands_.pop(command)){
                last.serial=command.serial;last.fault=Fault::none;last.hr=S_OK;
                try{
                    if(command.operation==Operation::shutdown){session.reset();return;}
                    if(command.operation==Operation::stop){session.reset();last.running=false;}
                    if(command.operation==Operation::start){session.reset();last=Telemetry{};last.serial=command.serial;session=std::make_unique<Session>(command,quit_.get(),cleanup_);last=session->telemetry();last.serial=command.serial;}
                    if(command.operation==Operation::mix){if(!session)throw Error("E_NOT_RUNNING","Audio session is not active");session->target(command.mix);}
                }catch(const Error&e){session.reset();last.running=false;last.fault=fault_of(e);last.hr=e.has_hr?static_cast<HRESULT>(e.hr):S_OK;}
                catch(...){session.reset();last.running=false;last.fault=Fault::internal;}
                report(last,true);
            }
            HANDLE events[4]={quit_.get(),wake_.get(),session?session->render_event():wake_.get(),session?session->capture_event():wake_.get()};
            DWORD wait=WaitForMultipleObjects(session?4:2,events,FALSE,50);
            if(wait==WAIT_OBJECT_0)break;
            try{
                if(wait==WAIT_FAILED)throw Error("E_INTERNAL","Worker event wait failed");
                if(session){
                    session->lifecycle(); // Reset/joins outside packet/GetBuffer paths.
                    auto now=std::chrono::steady_clock::now();
                    if(observer->dirty.exchange(false)||now>=next_verify){session->verify_devices();next_verify=now+std::chrono::milliseconds(250);}
                    if(wait==WAIT_OBJECT_0+2)session->render();
                    if(wait==WAIT_OBJECT_0+3)session->capture();
                    session->tick();auto serial=last.serial;last=session->telemetry();last.serial=serial;
                    if(now>=next_report){report(last,false);next_report=now+std::chrono::milliseconds(100);}
                }
            }catch(const Error&e){session.reset();last.running=false;last.fault=fault_of(e);last.hr=e.has_hr?static_cast<HRESULT>(e.hr):S_OK;report(last,false);}
            catch(...){session.reset();last.running=false;last.fault=Fault::internal;report(last,false);}
        }
    }catch(const Error&e){last.sequence=++sequence;last.ack=false;last.running=false;last.fault=fault_of(e);last.hr=e.has_hr?static_cast<HRESULT>(e.hr):S_OK;reports_.terminal(last);request_shutdown();}
    catch(...){last.sequence=++sequence;last.ack=false;last.running=false;last.fault=Fault::internal;reports_.terminal(last);request_shutdown();}
}
}
