// SPDX-License-Identifier: GPL-3.0-or-later
#include "windows.hpp"
#include <algorithm>
#include <chrono>
#include <condition_variable>
#include <deque>
#include <iostream>
#include <mutex>
#include <set>
#include <csignal>

namespace nv {
namespace {
std::atomic<bool> interrupted{false};
[[noreturn]]void fatal_own_process(){TerminateProcess(GetCurrentProcess(),1);std::abort();}
class IoThread {
    Handle ready_{CreateEventW(nullptr,TRUE,FALSE,nullptr)},done_{CreateEventW(nullptr,TRUE,FALSE,nullptr)},thread_;
public:
    IoThread(){if(!ready_.get()||!done_.get())throw Error("E_INTERNAL","Cannot create IO completion events");}
    void enter(){
        HANDLE duplicate=nullptr;
        if(!DuplicateHandle(GetCurrentProcess(),GetCurrentThread(),GetCurrentProcess(),&duplicate,THREAD_TERMINATE|SYNCHRONIZE,FALSE,0))fatal_own_process();
        thread_.reset(duplicate);SetEvent(ready_.get());
    }
    void finish(){SetEvent(done_.get());}
    bool wait(unsigned ms)const{return WaitForSingleObject(done_.get(),ms)==WAIT_OBJECT_0;}
    void cancel(){
        if(WaitForSingleObject(ready_.get(),0)==WAIT_OBJECT_0)CancelSynchronousIo(thread_.get());
    }
    void finish_bounded(unsigned ms){
        bounded_cancel([]{return GetTickCount64();},[&](unsigned n){return wait(n);},[&]{cancel();},[]{fatal_own_process();},ms);
    }
};
struct IoCompletion{IoThread&ticket;~IoCompletion(){ticket.finish();}};
BOOL WINAPI control_handler(DWORD type){
    if(type==CTRL_C_EVENT||type==CTRL_BREAK_EVENT||type==CTRL_CLOSE_EVENT){interrupted.store(true);return TRUE;}return FALSE;
}
void warning(State&s,const char*code,const char*message){for(auto&w:s.warnings)if(w["code"]==code)return;s.warnings.push_back({{"code",code},{"message",message}});}
json hello(){return {{"protocol_version",1},{"app_version",NVCLEAN_VERSION},{"engine_version",NVCLEAN_VERSION},
    {"capabilities",{{"methods",{"hello","devices","start","status","on","off","toggle","intensity","mic","reconnect","stop","doctor","shutdown"}},
    {"events",{"state"}},{"processing_rate_hz",rate},{"frame_samples",frame},{"channels",{1,2}},{"stdio",true},{"cross_session_control",false}}}};}
json devices(){json d={{"capture",json::array()},{"render",json::array()}};for(auto&x:enumerate())d[x.flow].push_back(x.value());return d;}
json doctor(const State&s){
    json checks=json::array();bool ok=true;
    auto add=[&](const char*name,bool good,const char*code,const char*detail,bool untested=false){
        checks.push_back({{"name",name},{"severity",good?"info":untested?"warning":"error"},{"ok",good},{"code",code},{"detail",detail}});
        if(!good&&!untested)ok=false;
    };
    add("build-target",true,"OK","Engine compiled for Windows x64; Windows 11 target is not a hardware support certification");
    try{Rnnoise library;auto c=calibrate(library);(void)c;add("rnnoise-offline",true,"OK","Packaged DLL exports/frame/default model executed with synthetic alignment fixture");}
    catch(const Error&e){add("rnnoise-offline",false,e.code.c_str(),e.what());}
    try{
        auto list=enumerate();bool cable=false,mic=false;
        for(auto&d:list){cable|=d.cable&&d.active;mic|=d.flow=="capture"&&d.active&&d.blocked.empty();}
        add("vb-cable",cable,cable?"OK":"E_CABLE_MISSING",cable?"Verified active VB-CABLE render endpoint found":"Install VB-CABLE separately; no driver is bundled");
        add("microphone-metadata",mic,mic?"OK":"E_MIC_NOT_FOUND",mic?"Eligible capture endpoint metadata found; permission not exercised":"No eligible active capture endpoint found");
    }catch(const Error&e){add("endpoints",false,e.code.c_str(),e.what());}
    bool invalid=false;for(auto&w:s.warnings)if(w["code"]=="E_CONFIG_INVALID")invalid=true;
    add("config",!invalid,invalid?"E_CONFIG_INVALID":"OK",invalid?"Invalid original preserved; defaults are in memory":"Configuration read without schema errors");
    if(s.available)add("streams",true,"OK","Selected capture/render streams are currently running");
    else add("streams",false,"NOT_TESTED","No stream was opened by doctor; microphone permission/negotiation/audio not exercised",true);
    add("end-to-end",false,"NOT_TESTED","Real microphone, VB-CABLE consumer, latency, drift and Windows support require manual hardware validation",true);
    return {{"ok",ok},{"checks",checks},{"state",s.value()}};
}
// JSON IO has its own bounded buffers. No slow stdout/JSON/disc on audio worker.
class Output {
    std::mutex mutex_;std::condition_variable ready_,space_;
    std::deque<std::string> lines_;std::size_t queued_bytes_=0;bool closing_=false;
    std::atomic<bool> failed_{false},abort_{false};
    std::atomic<ULONGLONG> deadline_{0};
    std::atomic<bool> watching_{true};
    AudioWorker&audio_;
    IoThread ticket_;std::thread thread_,watchdog_;
    void watch(){
        while(watching_){
            auto deadline=deadline_.load();
            if(deadline&&GetTickCount64()>=deadline){
                failed_=true;abort_=true;audio_.request_shutdown();space_.notify_all();
                ticket_.cancel();
            }
            Sleep(2);
        }
    }
    void run(){
        ticket_.enter();IoCompletion completed{ticket_};
        HANDLE out=GetStdHandle(STD_OUTPUT_HANDLE);
        for(;!abort_;){
            std::string line;
            {std::unique_lock<std::mutex> lock(mutex_);ready_.wait(lock,[&]{return closing_||abort_||!lines_.empty();});if(lines_.empty()||abort_)break;line=std::move(lines_.front());queued_bytes_-=line.size();lines_.pop_front();space_.notify_all();}
            deadline_=GetTickCount64()+1000; // Absolute per-line deadline, not reset on partial writes.
            std::size_t pos=0;while(pos<line.size()&&!abort_){
                DWORD written=0;if(!WriteFile(out,line.data()+pos,static_cast<DWORD>(line.size()-pos),&written,nullptr)||!written){failed_=true;audio_.request_shutdown();space_.notify_all();return;}pos+=written;
            }
            deadline_=0;
        }
    }
public:
    explicit Output(AudioWorker&a):audio_(a),thread_([this]{run();}),watchdog_([this]{watch();}){}
    ~Output(){close();}
    bool send(const json&j,bool mandatory=true){
        return send_text(j.dump(),mandatory);
    }
    bool send_text(std::string text,bool mandatory=true){
        if(text.size()>65536)throw Error("E_INTERNAL","Response exceeds 65536 UTF-8 bytes.");
        text+='\n';
        std::unique_lock<std::mutex> lock(mutex_);
        auto capacity=[&]{return lines_.size()<16&&queued_bytes_+text.size()<=1048576;};
        if(!mandatory&&!capacity())return false;
        if(!space_.wait_for(lock,std::chrono::seconds(1),[&]{return capacity()||failed_;})||failed_){audio_.request_shutdown();throw Error("E_TIMEOUT","stdout consumer stalled");}
        queued_bytes_+=text.size();
        lines_.push_back(std::move(text));ready_.notify_one();return true;
    }
    bool failed()const{return failed_;}
    void close(){
        if(!thread_.joinable())return;
        {std::lock_guard<std::mutex> lock(mutex_);closing_=true;ready_.notify_all();}
        // A broken/unread stdout must not keep capture/process alive forever.
        auto remaining=audio_.cleanup_remaining(1000);
        if(!remaining)fatal_own_process();
        if(!ticket_.wait(remaining)){abort_=true;failed_=true;audio_.request_shutdown();ready_.notify_all();remaining=audio_.cleanup_remaining(500);if(!remaining)fatal_own_process();ticket_.finish_bounded(remaining);}
        thread_.join();
        watching_=false;if(watchdog_.joinable())watchdog_.join();
    }
};
class Input {
    std::mutex mutex_;std::condition_variable space_;
    std::deque<std::string> lines_;
    std::atomic<bool> done_{false},fatal_{false},closing_{false};
    AudioWorker& audio_;
    IoThread ticket_;std::thread thread_;
    void run(){
        ticket_.enter();IoCompletion completed{ticket_};
        std::string line;line.reserve(65536);
        HANDLE in=GetStdHandle(STD_INPUT_HANDLE);std::array<char,4096> chunk;
        while(!closing_){
            DWORD n=0;if(!ReadFile(in,chunk.data(),static_cast<DWORD>(chunk.size()),&n,nullptr)||!n){if(!line.empty())fatal_=true;break;}
            for(DWORD i=0;i<n;++i){
                if(chunk[i]=='\n'){
                    std::unique_lock<std::mutex> lock(mutex_);
                    space_.wait(lock,[&]{return lines_.size()<16||closing_;});
                    if(closing_)break;
                    lines_.push_back(std::move(line));line.clear();line.reserve(65536);
                }else {if(line.size()>=65536){fatal_=true;closing_=true;break;}line.push_back(chunk[i]);}
            }
        }
        // EOF or malformed framing cancels capture without waiting for JSON dispatch.
        done_=true;audio_.request_shutdown();
    }
public:
    explicit Input(AudioWorker&a):audio_(a),thread_([this]{run();}){}
    ~Input(){close();}
    bool pop(std::string&line){std::lock_guard<std::mutex>lock(mutex_);if(lines_.empty())return false;line=std::move(lines_.front());lines_.pop_front();space_.notify_one();return true;}
    bool done()const{return done_;}bool fatal()const{return fatal_;}
    void close(){
        if(!thread_.joinable())return;
        closing_=true;space_.notify_all();auto remaining=audio_.cleanup_remaining(500);if(!remaining)fatal_own_process();ticket_.finish_bounded(remaining);
        thread_.join();
    }
};
class Controller {
    AudioWorker& worker_;Output& out_;ConfigFile* config_;
    State state_;
    bool started_=false;
    std::uint64_t serial_=0,seq_=0,last_report_=0;
    std::uint64_t underrun_base_=0,overrun_base_=0,discontinuity_base_=0;
    json published_;
    unsigned retry_=0;
    bool scheduled_=false;
    std::chrono::steady_clock::time_point retry_at_;
    void publish(){
        auto value=state_.value();value["revision"]=0;
        if(published_==value)return;
        if(state_.revision>=9007199254740990ULL||seq_>=9007199254740990ULL)throw Error("E_INTERNAL","Session counter exhausted; restart engine");
        ++state_.revision;published_=value;
        out_.send({{"v",1},{"event","state"},{"seq",++seq_},{"state",state_.value()}},true);
    }
    void apply(const Telemetry&t){
        if(t.sequence<=last_report_)return;
        last_report_=t.sequence;
        if(t.mmcss_unavailable)warning(state_,"W_MMCSS_UNAVAILABLE","MMCSS Audio priority was unavailable; normal scheduling remains in use");
        state_.available=state_.source_connected=state_.output_connected=t.running;
        state_.queued_ms=t.running?t.queued_ms:0;state_.ppm=t.running?t.ppm:0;
        constexpr std::uint64_t limit=9007199254740991ULL;
        if(t.underruns>limit-underrun_base_||t.overruns>limit-overrun_base_||t.discontinuities>limit-discontinuity_base_){worker_.request_shutdown();throw Error("E_INTERNAL","Session metric counter exhausted; restart engine");}
        state_.underruns=underrun_base_+t.underruns;state_.overruns=overrun_base_+t.overruns;
        if(discontinuity_base_+t.discontinuities>state_.discontinuities)warning(state_,"W_AUDIO_DISCONTINUITY","Audio discontinuity: DSP, dry delay and queues reset together");
        state_.discontinuities=discontinuity_base_+t.discontinuities;
        if(t.channels)state_.channels=t.channels;
        if(t.capture_rate)state_.capture_rate=t.capture_rate;
        if(t.render_rate)state_.render_rate=t.render_rate;
        state_.dry_delay=t.delay;
        if(t.fault!=Fault::none){auto e=telemetry_error(t);state_.error=e.value();state_.phase=started_?(e.retryable?"waiting_device":"error"):"idle";
            if(started_&&e.retryable&&!scheduled_&&retry_<4){static constexpr int seconds[]={1,2,4,8};retry_at_=std::chrono::steady_clock::now()+std::chrono::seconds(seconds[retry_++]);scheduled_=true;}}
        else if(t.running){state_.phase="running";state_.error=nullptr;retry_=0;scheduled_=false;}
        publish();
    }
    Telemetry command(Operation operation,const std::string&mic={},const std::string&output={},double mix=0){
        AudioCommand c;c.serial=++serial_;c.operation=operation;c.mix=mix;
        auto m=wide(mic),o=wide(output);
        if(unicode_length(mic)>4096||unicode_length(output)>4096||m.size()>8192||o.size()>8192)throw Error("E_INVALID_ARGUMENT","Device ID exceeds4096 Unicode scalars");
        std::copy(m.begin(),m.end(),c.mic.begin());std::copy(o.begin(),o.end(),c.output.begin());
        if(operation==Operation::start){
            // Metric totals belong to the logical session, not COM reconnections.
            underrun_base_=state_.underruns;overrun_base_=state_.overruns;discontinuity_base_=state_.discontinuities;
        }
        if(!admit_command(worker_,c)){
            if(operation==Operation::stop)return Telemetry{};
            throw Error("E_NOT_RUNNING","Audio cancelled by EOF/shutdown");
        }
        auto deadline=std::chrono::steady_clock::now()+std::chrono::seconds(4);
        Telemetry t;
        while(std::chrono::steady_clock::now()<deadline&&!interrupted){
            if(worker_.cancellation_requested()){
                await_cleanup(worker_);
                if(operation==Operation::stop)return Telemetry{};
                throw Error("E_NOT_RUNNING","Audio cancelled by EOF/shutdown");
            }
            if(operation==Operation::stop&&!worker_.cleanup_remaining())throw Error("E_TIMEOUT","Worker cleanup exceeded shutdown deadline");
            while(worker_.poll(t)){
                if(t.ack&&t.serial==c.serial){
                    if(operation==Operation::start&&t.running){state_.mic_id=mic;state_.output_id=output;}
                    apply(t);if(t.fault!=Fault::none)throw telemetry_error(t);return t;
                }
                if(!t.ack&&t.serial>=c.serial)apply(t);
            }
            Sleep(2);
        }
        worker_.request_shutdown();state_.available=state_.source_connected=state_.output_connected=false;state_.phase="error";
        Error e("E_TIMEOUT","Audio command timed out; worker cancelled");state_.error=e.value();publish();throw e;
    }
    void save(){if(config_){config_->save({state_.mic_id,state_.output_id,state_.last_positive},state_.warnings);publish();}}
    void stop(){
        scheduled_=false;retry_=0;
        worker_.begin_cleanup();
        const auto previous=state_;
        // available is only valid in running, even if admission/cleanup fails.
        state_.phase="stopping";state_.available=state_.source_connected=state_.output_connected=false;
        state_.effect_requested=false;state_.intensity=0;
        try{complete_stop(worker_,started_||previous.available,[&]{command(Operation::stop);});}
        catch(const Error&e){
            if(worker_.cancellation_requested()){
                state_.phase="error";state_.error=e.value();state_.queued_ms=state_.ppm=0;
            }else{
                auto revision=state_.revision;state_=previous;state_.revision=revision;
            }
            if(e.code=="E_TIMEOUT")worker_.request_shutdown();
            else worker_.finish_stop();
            publish();throw;
        }
        started_=false;
        state_.phase="idle";state_.available=state_.source_connected=state_.output_connected=false;
        state_.effect_requested=false;state_.intensity=0;state_.error=nullptr;state_.queued_ms=state_.ppm=0;publish();
    }
public:
    Controller(AudioWorker&w,Output&o,ConfigFile*c,State initial):worker_(w),out_(o),config_(c),state_(std::move(initial)){
        published_=state_.value();published_["revision"]=0;
    }
    const State&state()const{return state_;}
    void tick(){
        Telemetry t;while(worker_.poll(t))if(!t.ack)apply(t);
        if(worker_.cancellation_requested()){
            scheduled_=false;state_.available=state_.source_connected=state_.output_connected=false;
            if(state_.phase=="running")state_.phase="stopping";
            publish();return;
        }
        if(scheduled_&&std::chrono::steady_clock::now()>=retry_at_){scheduled_=false;
            try{command(Operation::start,state_.mic_id,state_.output_id,state_.intensity);}catch(const Error&){/* apply scheduled the next bounded retry */}
        }
    }
    json dispatch(const Request&r){
        const auto&m=r.method;
        if(m=="hello")return hello();
        if(m=="status")return state_.value();
        if(m=="devices")return devices();
        if(m=="doctor")return doctor(state_);
        if(m=="stop"||m=="shutdown"){
            if(m=="shutdown")worker_.request_shutdown();
            stop();
            if(m=="stop")worker_.finish_stop();
            return state_.value();
        }
        if(m=="start"){
            if(started_)throw Error("E_BUSY","Session already started; use mic/reconnect/stop");
            auto mic=r.params["mic_id"].get<std::string>(),output=r.params["output_id"].get<std::string>();
            validate_pair(enumerate(),mic,output);
            auto previous=state_;
            state_.mic_id=mic;state_.output_id=output;state_.phase="starting";state_.intensity=0;state_.effect_requested=false;
            state_.underruns=state_.overruns=state_.discontinuities=0;state_.error=nullptr;publish();
            try{command(Operation::start,mic,output,0);started_=true;save();}
            catch(...){auto revision=state_.revision;state_=previous;state_.revision=revision;state_.phase="idle";state_.available=state_.source_connected=state_.output_connected=false;publish();throw;}
            return state_.value();
        }
        if(!started_)throw Error("E_NOT_RUNNING","start must select devices first");
        if(m=="on"||m=="off"||m=="toggle"||m=="intensity"){
            double x=m=="on"?state_.last_positive:m=="off"?0:m=="toggle"?(state_.effect_requested?0:state_.last_positive):r.params["value"].get<double>();
            if(state_.available)command(Operation::mix,{}, {},x);
            state_.set_intensity(x);publish();save();return state_.value();
        }
        if(m=="reconnect"){
            retry_=0;scheduled_=false;command(Operation::start,state_.mic_id,state_.output_id,state_.intensity);return state_.value();
        }
        if(m=="mic"){
            auto id=r.params["id"].get<std::string>();validate_pair(enumerate(),id,state_.output_id);
            const auto old=state_.mic_id;
            try{command(Operation::start,id,state_.output_id,state_.intensity);state_.mic_id=id;publish();save();}
            catch(...){try{command(Operation::start,old,state_.output_id,state_.intensity);}catch(const Error&){/* original IDs retained, explicit failed session */}throw;}
            return state_.value();
        }
        throw Error("E_INVALID_ARGUMENT","Unknown method");
    }
};
State initial_state(ConfigFile*config){
    State s;
    if(config){auto c=config->load(s.warnings);s.mic_id=c.mic_id;s.output_id=c.output_id;s.last_positive=c.last_positive;}
    warning(s,"W_FEEDBACK_EXTERNAL","Other apps can route CABLE Output back to the microphone; no echo cancellation is provided");
    return s;
}
int serve(){
    Apartment apartment;
    SetConsoleCtrlHandler(control_handler,TRUE);
    AudioWorker audio;Output output(audio);
    std::unique_ptr<ConfigFile>config;State initial;
    try{config=std::make_unique<ConfigFile>();initial=initial_state(config.get());}
    catch(const Error&){initial=initial_state(nullptr);warning(initial,"E_CONFIG_WRITE_FAILED","Configuration location is unavailable");}
    Controller controller(audio,output,config.get(),initial);
    Input input(audio);std::set<std::int64_t> ids;int exit=0;bool shutdown=false;
    try{
        while(!interrupted&&!shutdown&&!output.failed()){
            controller.tick(); // Critical failures must win even under continuous requests.
            std::string line;
            if(input.pop(line)){
                std::int64_t id;
                try{id=safe_id(strict_json(line));if(!ids.insert(id).second)throw Error("E_INVALID_ARGUMENT","Duplicate request ID");}
                catch(const Error&e){std::cerr<<e.what()<<'\n';exit=2;break;}
                // Bound per-session bookkeeping; controlled restart, never unbounded memory.
                if(ids.size()>65536){std::cerr<<"Session request limit reached; restart engine\n";exit=1;break;}
                try{
                    auto r=parse_request(line);auto result=controller.dispatch(r);
                    output.send_text(response_line(id,result,controller.state().value()));
                    shutdown=r.method=="shutdown";
                }catch(const Error&e){output.send({{"v",1},{"id",id},{"ok",false},{"error",e.value()},{"state",controller.state().value()}});}
            }else{
                if(input.done()){exit=input.fatal()?2:0;break;}
                controller.tick();Sleep(5);
            }
        }
        if(output.failed())exit=1;
    }catch(const Error&e){std::cerr<<e.what()<<'\n';exit=1;}
    catch(const std::exception&){std::cerr<<"Internal protocol failure\n";exit=1;}
    audio.request_shutdown();input.close();audio.shutdown();output.close();return output.failed()?1:exit;
}
}
}
int main(int argc,char**argv){
    using namespace nv;
    try{
        if(argc==2&&std::string(argv[1])=="--version"){std::cout<<"nvclean-engine "<<NVCLEAN_VERSION<<'\n';return 0;}
        if(argc!=3){std::cerr<<"Usage: nvclean-engine serve --stdio | devices --json | doctor --json | self-test --json | --version\n";return 2;}
        std::string command=argv[1],option=argv[2];
        if(command=="serve"&&option=="--stdio")return nv::serve();
        if(option!="--json"||!(command=="devices"||command=="doctor"||command=="self-test"))return 2;
        if(command=="self-test"){
            auto report=real_self_test();std::cout<<report.dump()<<'\n';
            return report["ok"].get<bool>()?0:report.contains("error")&&report["error"]["code"]=="E_INTERNAL"?1:3;
        }
        Apartment apartment;
        if(command=="devices"){
            auto text=devices().dump();
            if(text.size()<=65536){std::cout<<text<<'\n';return 0;}
            auto report=json{{"ok",false},{"checks",json::array({{{"name","serialization"},{"severity","error"},{"ok",false},{"code","E_INTERNAL"},{"detail","Response exceeds 65536 UTF-8 bytes."}}})},{"state",State{}.value()}};
            std::cout<<report.dump()<<'\n';return 1;
        }
        State state;try{ConfigFile config;state=initial_state(&config);}catch(const Error&){state=initial_state(nullptr);warning(state,"E_CONFIG_WRITE_FAILED","Configuration location unavailable");}
        auto report=doctor(state);std::cout<<report.dump()<<'\n';return report["ok"].get<bool>()?0:3;
    }catch(const Error&e){std::cerr<<e.code<<": "<<e.what()<<'\n';return e.code=="E_INVALID_ARGUMENT"?2:e.code=="E_INTERNAL"?1:3;}
    catch(const std::exception&){std::cerr<<"Internal engine failure\n";return 1;}
}
