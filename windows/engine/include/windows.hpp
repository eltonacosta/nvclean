// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "core.hpp"
#include "dsp.hpp"
#include "lifecycle.hpp"
#include <windows.h>
#include <mmdeviceapi.h>
#include <audioclient.h>
#include <thread>
#include <filesystem>
#if !defined(_M_X64) && !defined(__x86_64__)
#error Initial Windows target is x64 only, not ARM64 or x86
#endif

namespace nv {
template<class T> class ComPtr {
    T* p_=nullptr;
public:
    ComPtr()=default;~ComPtr(){reset();}
    ComPtr(const ComPtr&)=delete;ComPtr&operator=(const ComPtr&)=delete;
    T*operator->()const{return p_;}T*get()const{return p_;}
    T**put(){reset();return &p_;}
    void reset(){if(p_){p_->Release();p_=nullptr;}}
};
class Handle {
    HANDLE h_=nullptr;
public:
    Handle()=default;explicit Handle(HANDLE h):h_(h){}~Handle(){reset();}
    Handle(const Handle&)=delete;Handle&operator=(const Handle&)=delete;
    HANDLE get()const{return h_;}
    void reset(HANDLE h=nullptr){if(h_&&h_!=INVALID_HANDLE_VALUE)CloseHandle(h_);h_=h;}
};
struct Apartment {
    Apartment();~Apartment();
};
void check(HRESULT hr,const char* context);
std::wstring wide(const std::string& s);
std::string utf8(const std::wstring& s);
std::filesystem::path executable_dir();
std::string sha256(const void*data,std::size_t size);
json real_self_test();
std::vector<Device> enumerate();
class Rnnoise final:public NoiseApi {
    HMODULE module_=nullptr;
    using FrameSize=int(__cdecl*)();
    using Create=void*(__cdecl*)(void*);
    using Destroy=void(__cdecl*)(void*);
    using Process=float(__cdecl*)(void*,float*,const float*);
    Create create_=nullptr;Destroy destroy_=nullptr;Process process_=nullptr;
public:
    Rnnoise();~Rnnoise();
    Rnnoise(const Rnnoise&)=delete;Rnnoise&operator=(const Rnnoise&)=delete;
    void*create()override{return create_(nullptr);}
    void destroy(void*s)noexcept override{destroy_(s);}
    void process(void*s,float*out,const float*in)override{process_(s,out,in);}
    json identity()const;
};
class ConfigFile {
    std::filesystem::path path_;
    bool invalid_=false;
public:
    explicit ConfigFile(std::filesystem::path isolated={});
    Config load(json& warnings);
    void save(const Config&,json& warnings);
};
// Each command is fixed-size. Main thread never calls a COM audio interface.
enum class Operation {start,stop,mix,shutdown};
struct AudioCommand {
    std::uint64_t serial=0; Operation operation=Operation::stop;
    std::array<wchar_t,8193> mic{},output{}; // 4096 Unicode scalars may need8192 UTF16 units.
    double mix=0;
};
enum class Fault {none,disconnected,access,busy,format,clock,dll,dll_invalid,abi,stall,timeout,internal,mutex_busy};
struct Telemetry {
    std::uint64_t sequence=0;
    std::uint64_t serial=0,underruns=0,overruns=0,discontinuities=0;
    bool running=false,ack=false;
    bool mmcss_unavailable=false;
    unsigned channels=0,capture_rate=0,render_rate=0,delay=0;
    double queued_ms=0,ppm=0;
    Fault fault=Fault::none;
    HRESULT hr=S_OK;
};
Error telemetry_error(const Telemetry&);
class AudioWorker {
    Spsc<AudioCommand,16> commands_;
    Reports<Telemetry> reports_;
    Handle wake_,quit_,stopped_;
    CleanupDeadline cleanup_;
    std::atomic<bool> supervised_{true};
    std::thread thread_,supervisor_;
    void run()noexcept;
public:
    AudioWorker();~AudioWorker();
    bool submit(const AudioCommand&);
    bool poll(Telemetry&t){return reports_.poll(t);}
    void begin_cleanup(){cleanup_.begin();}
    void finish_stop(){if(!cancellation_requested())cleanup_.clear();}
    void request_shutdown(){cleanup_.terminal();SetEvent(quit_.get());}
    unsigned cleanup_remaining(unsigned cap=2000)const{return cleanup_.remaining(cap);}
    CleanupDeadline&cleanup_deadline(){return cleanup_;}
    bool cancellation_requested()const{return WaitForSingleObject(quit_.get(),0)==WAIT_OBJECT_0;}
    bool wait_stopped(unsigned ms)const{return WaitForSingleObject(stopped_.get(),ms)==WAIT_OBJECT_0;}
    void shutdown();
};
std::wstring user_mutex_name();
}
