// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "core.hpp"
#include "lifecycle.hpp"
#include <thread>
#include <chrono>
#include <algorithm>
namespace nv {
// The borrowed COM service is never AddRef/Released here; the worker owns it
// until stop+join completes. Injectable adapter enables lifecycle tests on Linux.
template<class Adapter>class ClockThread {
    Adapter adapter_;
    std::atomic<bool> stop_{false},ready_{false},done_{false},failed_{false};
    std::atomic<double> requested_{0},applied_{0};
    std::atomic<std::uint64_t> generation_{1},applied_generation_{0};
    std::atomic<std::uint64_t> request_stamp_{0},applied_serial_{0};
    std::atomic<std::uint64_t> heartbeat_{0};
    std::atomic<std::int32_t> hr_{0};
    std::thread thread_;
    void run()noexcept{
        bool initialized=false;
        try{
            adapter_.initialize();initialized=true;
            auto generation=generation_.load(std::memory_order_acquire);
            double last_ppm=0;
            auto last_success=std::chrono::steady_clock::now();
            bool nominal=true;
            while(!stop_.load(std::memory_order_acquire)){
                if(generation!=generation_.load(std::memory_order_acquire))break;
                auto serial=request_stamp_.load(std::memory_order_acquire);
                if(serial&1)continue;
                auto ppm=requested_.load(std::memory_order_acquire);
                if(serial!=request_stamp_.load(std::memory_order_acquire))continue;
                // Enforce bounds/slew here using elapsed successful wall time,
                // never trusting request count or a delayed producer controller.
                auto now=std::chrono::steady_clock::now();
                const auto dt=std::chrono::duration<double>(now-last_success).count();
                ppm=nominal?0:std::clamp(ppm,-1000.0,1000.0);
                if(!nominal)ppm=last_ppm+std::clamp(ppm-last_ppm,-100*dt,100*dt);
                if(stop_||generation!=generation_)break;
                auto h=adapter_.set_rate(48000*(1+ppm/1000000));
                if(generation!=generation_.load(std::memory_order_acquire)||stop_)break;
                hr_=h;if(h<0){failed_=true;ready_=true;adapter_.notify_failure();break;}
                applied_=ppm;applied_generation_=generation;applied_serial_=serial;ready_=true;
                heartbeat_.fetch_add(1,std::memory_order_release);
                last_success=std::chrono::steady_clock::now();last_ppm=ppm;nominal=false;
                // Control only, no MMCSS; coalesce latest request at <=100Hz.
                for(unsigned n=0;n<10&&!stop_;++n)std::this_thread::sleep_for(std::chrono::milliseconds(1));
            }
        }catch(...){hr_=static_cast<std::int32_t>(0x80004005);failed_=true;ready_=true;adapter_.notify_failure();}
        if(initialized)adapter_.uninitialize();
        done_=true;
    }
public:
    explicit ClockThread(Adapter adapter):adapter_(std::move(adapter)),thread_([this]{run();}){}
    ClockThread(const ClockThread&)=delete;ClockThread&operator=(const ClockThread&)=delete;
    ~ClockThread(){if(thread_.joinable()){request_stop();if(!join_for(500))std::terminate();}}
    void request(double ppm){
        request_stamp_.fetch_add(1,std::memory_order_acq_rel);
        requested_.store(ppm,std::memory_order_release);
        request_stamp_.fetch_add(1,std::memory_order_release);
    }
    void request_stop(){generation_.fetch_add(1,std::memory_order_acq_rel);stop_.store(true,std::memory_order_release);}
    bool ready()const{return ready_;}bool failed()const{return failed_;}
    std::int32_t hresult()const{return hr_;}double applied()const{return applied_;}
    std::uint64_t applied_generation()const{return applied_generation_;}
    std::uint64_t applied_serial()const{return applied_serial_;}
    std::uint64_t heartbeat()const{return heartbeat_;}
    bool join_for(unsigned ms){
        const auto deadline=std::chrono::steady_clock::now()+std::chrono::milliseconds(ms);
        while(!done_&&std::chrono::steady_clock::now()<deadline)std::this_thread::sleep_for(std::chrono::milliseconds(1));
        if(!done_)return false;
        if(thread_.joinable())thread_.join();
        return true;
    }
};
}
