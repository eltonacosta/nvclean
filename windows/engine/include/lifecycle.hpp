// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "core.hpp"
namespace nv {
// Only metrics are expendable. A terminal slot is written once, then immutable.
// Producer must stop after publishing terminal. Release/acquire protects payload.
template<class T,unsigned Metrics=32,unsigned Critical=64>class Reports {
    Spsc<T,Metrics> metrics_;
    Spsc<T,Critical> critical_;
    T terminal_{};
    std::atomic<bool> terminal_ready_{false};
    bool terminal_read_=false;
    bool terminal_written_=false;
public:
    bool publish(const T&t,bool mandatory){return mandatory?critical_.push(t):metrics_.push(t);}
    void terminal(const T&t){if(terminal_written_)return;terminal_written_=true;terminal_=t;terminal_ready_.store(true,std::memory_order_release);}
    bool poll(T&t){
        if(terminal_ready_.load(std::memory_order_acquire)&&!terminal_read_){t=terminal_;terminal_read_=true;return true;}
        return critical_.pop(t)||metrics_.pop(t);
    }
};
// Testable shutdown policy: cancellation/EOF never submits a command to a dead
// worker. Completion is observed independently from command/report queues.
template<class Worker,class StopCommand>void complete_stop(Worker&w,bool active,StopCommand command){
    auto cancelled_completion=[&]{
        w.request_shutdown();
        if(!w.wait_stopped(1500))throw Error("E_TIMEOUT","Worker cleanup exceeded shutdown deadline");
    };
    if(w.cancellation_requested())cancelled_completion();
    else if(active){
        try{command();}
        catch(const Error&){
            // EOF may win after the precheck but before admission/ACK. Only a
            // completed worker proves stop; never treat an E_BUSY as success.
            if(!w.cancellation_requested())throw;
            cancelled_completion();
        }
    }
}
// Returns false only when cancellation cleanup completed instead of admission.
// An actual full queue remains E_BUSY; callers cannot confuse it with EOF.
template<class Worker,class Command>bool admit_command(Worker&w,const Command&c){
    if(w.submit(c))return true;
    if(w.cancellation_requested()){
        if(!w.wait_stopped(1500))throw Error("E_TIMEOUT","Worker cleanup exceeded shutdown deadline");
        return false;
    }
    throw Error("E_BUSY","Audio command queue is full",true);
}
// Absolute deadline helper used by IO cleanup; retries never extend the budget.
template<class Clock,class Wait,class Cancel,class Fatal>
void bounded_cancel(Clock clock,Wait wait,Cancel cancel,Fatal fatal,unsigned budget){
    const auto deadline=clock()+budget;
    while(!wait(2)){
        if(clock()>=deadline){fatal();return;}
        cancel();
    }
}
}
