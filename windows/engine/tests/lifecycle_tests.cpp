// SPDX-License-Identifier: GPL-3.0-or-later
#include "lifecycle.hpp"
#include "clock_thread.hpp"
#include <condition_variable>
#include <mutex>
#include <iostream>
#include <memory>
namespace {
void require(bool x,const char*m){if(!x)throw std::runtime_error(m);}
struct FakeWorker{
    bool cancelled=false,stopped=false,cancel_at_submit=false;unsigned submitted=0,waits=0;
    bool cancellation_requested()const{return cancelled;}
    void request_shutdown(){cancelled=true;stopped=true;}
    bool wait_stopped(unsigned ms){++waits;require(ms<=1500,"cleanup deadline");return stopped;}
    unsigned cleanup_remaining()const{return 1500;}
    bool submit(int){++submitted;if(cancel_at_submit){cancelled=true;stopped=true;}return false;}
};
std::uint64_t fake_time=0;
std::uint64_t fake_clock(){return fake_time;}
struct NeverCompletes{
    nv::CleanupDeadline deadline{fake_clock};
    bool cancelled=false;
    unsigned waits=0,total_wait=0;
    bool cancellation_requested()const{return cancelled;}
    void request_shutdown(){cancelled=true;deadline.begin();}
    bool submit(int){request_shutdown();return false;}
    unsigned cleanup_remaining()const{return deadline.remaining();}
    bool wait_stopped(unsigned ms){++waits;total_wait+=ms;fake_time+=ms;return false;}
};
void absolute_teardown(){
    fake_time=0;NeverCompletes worker;worker.deadline.begin();
    // Precheck is live, submit injects EOF; completion never arrives. Production
    // complete_stop must not repeat the expired wait from admit_command.
    try{nv::complete_stop(worker,true,[&]{nv::admit_command(worker,1);});throw std::runtime_error("missing timeout");}
    catch(const nv::Error&e){require(e.code=="E_TIMEOUT","never-completes timeout");}
    require(worker.waits==1&&worker.total_wait==2000&&worker.deadline.expired(),"one absolute deadline no renewed completion wait");
    worker.request_shutdown();require(worker.cleanup_remaining()==0,"later worker shutdown cannot renew deadline");
    // IO/worker/output share remaining budget across phases, regardless of when
    // EOF appears. Fake time is injected into the same production deadline class.
    for(unsigned cancel_phase=0;cancel_phase<4;++cancel_phase){
        fake_time=0;nv::CleanupDeadline deadline(fake_clock);deadline.begin();
        unsigned total=0;
        for(unsigned phase=0;phase<4;++phase){
            if(phase==cancel_phase)deadline.begin();
            auto allowance=deadline.remaining(700);fake_time+=allowance;total+=allowance;
        }
        require(total==2000&&deadline.expired(),"phase cancellation never resets total stop/IO/worker/flush budget");
        deadline.begin();require(deadline.remaining()==0,"expired cleanup stays expired for supervisor");
    }
    fake_time=0;nv::CleanupDeadline race(fake_clock);race.begin();fake_time=800;race.terminal();race.clear();
    require(race.remaining()==1200,"normal-stop clear cannot erase concurrent terminal EOF deadline");
    fake_time=2000;race.terminal();race.begin();require(race.expired(),"terminal deadline immutable across later phases");
}
void shutdown_eof(){
    nv::State s;s.phase="running";s.mic_id="fictional-mic";s.output_id="fictional-cable";s.available=s.source_connected=s.output_connected=true;s.on();
    FakeWorker worker;worker.request_shutdown(); // EOF wins race while shutdown queued.
    nv::complete_stop(worker,true,[&]{++worker.submitted;throw std::runtime_error("must not await dead worker ACK");});
    s.phase="idle";s.available=s.source_connected=s.output_connected=false;s.intensity=0;s.effect_requested=false;
    require(worker.submitted==0&&worker.waits==1&&worker.stopped,"EOF+shutdown no ACK wait");
    require(s.value()["phase"]=="idle"&&!s.enabled(),"valid idle confirmation after cleanup");
    nv::complete_stop(worker,false,[&]{++worker.submitted;});require(worker.submitted==0,"idempotent shutdown");
    FakeWorker live;nv::complete_stop(live,true,[&]{++live.submitted;});require(live.submitted==1,"normal stop submits once");
    // Exact review interleaving: complete_stop precheck observes live; EOF is
    // injected by submit, which refuses admission before a command can get ACK.
    FakeWorker raced;raced.cancel_at_submit=true;
    nv::complete_stop(raced,true,[&]{require(!nv::admit_command(raced,1),"cancelled admission is completion not E_BUSY");});
    require(raced.submitted==1&&raced.waits==1&&raced.stopped,"EOF after precheck before submit waits completion");
    FakeWorker legacy_race;
    nv::complete_stop(legacy_race,true,[&]{legacy_race.request_shutdown();throw nv::Error("E_BUSY","simulated refusal after precheck");});
    require(legacy_race.waits==1,"cancellation during throwing command still waits completion");
    FakeWorker full;
    try{nv::complete_stop(full,true,[&]{nv::admit_command(full,1);});throw std::runtime_error("real full queue swallowed");}
    catch(const nv::Error&e){require(e.code=="E_BUSY"&&full.waits==0,"real full queue preserved not cancelled");}
}
struct Report{unsigned sequence=0;bool available=false,fault=false,ack=false;};
void reliable_fault(){
    nv::Reports<Report>channel;
    for(unsigned i=1;i<=32;++i)require(channel.publish({i,true,false,false},false),"fill metrics");
    require(!channel.publish({33,true,false,false},false),"metrics may coalesce only");
    for(unsigned i=34;i<98;++i)require(channel.publish({i,true,false,true},true),"fill critical ACKs");
    require(!channel.publish({98,false,true,false},true),"critical saturation detected");
    channel.terminal({99,false,true,false}); // Final failure cannot be dropped.
    unsigned revision=0,responses=0;bool available=true,seen_fault=false;
    for(unsigned request=0;request<10000;++request){
        // Same drain-before-request discipline used by serve loop.
        Report r;
        while(channel.poll(r)){if(r.sequence>revision){revision=r.sequence;available=r.available;seen_fault=r.fault;} }
        ++responses; // status/hello flood cannot starve updates or lose response.
        require(!available&&seen_fault,"terminal fault wins over queued old running metrics");
    }
    require(responses==10000&&revision==99,"flood converges without losing response");
}
void cancellation_deadline(){
    for(bool handle_available:{false,true})for(bool cancel_succeeds:{false,true}){
        unsigned clock=0,calls=0,fatals=0;bool done=false;
        nv::bounded_cancel([&]{return clock;},[&](unsigned ms){clock+=ms;return done;},[&]{++calls;if(handle_available&&cancel_succeeds)done=true;},[&]{++fatals;},50);
        require(clock<=52,"absolute cancellation bound even when OS cancellation fails");
        require(fatals==static_cast<unsigned>(!handle_available||!cancel_succeeds),"own-process fatal path when IO cannot cancel");
        require(calls>0,"cancellation attempted");
    }
}
struct Record{
    std::mutex mutex;std::condition_variable cv;
    std::thread::id initialize_thread,release_thread;
    std::vector<std::thread::id>call_threads;
    std::vector<double>rates;
    std::vector<std::chrono::steady_clock::time_point>times;
    bool blocked=false,entered=false,allow=false,fail_init=false;
};
struct FakeClock{
    std::shared_ptr<Record>r;
    void initialize(){if(r->fail_init)throw std::runtime_error("fake COM failure");std::lock_guard<std::mutex>lock(r->mutex);r->initialize_thread=std::this_thread::get_id();}
    void uninitialize(){std::lock_guard<std::mutex>lock(r->mutex);r->release_thread=std::this_thread::get_id();}
    void notify_failure()noexcept{}
    std::int32_t set_rate(double rate){
        std::unique_lock<std::mutex>lock(r->mutex);r->call_threads.push_back(std::this_thread::get_id());r->rates.push_back(rate);r->times.push_back(std::chrono::steady_clock::now());r->entered=true;r->cv.notify_all();
        if(r->blocked)r->cv.wait(lock,[&]{return r->allow;});
        return 0;
    }
};
void clock_ownership(){
    const auto owner=std::this_thread::get_id();auto r=std::make_shared<Record>();
    {
        nv::ClockThread<FakeClock>control(FakeClock{r});
        for(unsigned n=0;!control.ready()&&n<1000;++n)std::this_thread::sleep_for(std::chrono::milliseconds(1));
        require(control.ready()&&!control.failed(),"nominal startup confirmed");control.request(25);
        for(unsigned n=0;control.applied()!=25&&n<1000;++n)std::this_thread::sleep_for(std::chrono::milliseconds(1));
        require(control.applied()==25,"requested ppm applied");
        control.request(0);control.request_stop();require(control.join_for(500),"bounded clock join");
    }
    require(r->initialize_thread==r->release_thread&&r->initialize_thread!=owner,"MTA init/uninit control only");
    require(!r->rates.empty()&&r->rates.front()==48000,"nominal call on control thread");
    for(auto id:r->call_threads)require(id==r->initialize_thread&&id!=owner,"all SetSampleRate off owner/realtime");
    for(std::size_t i=1;i<r->rates.size();++i){
        double dt=std::chrono::duration<double>(r->times[i]-r->times[i-1]).count();
        double difference=std::abs(r->rates[i]-r->rates[i-1])/48000*1000000;
        require(difference<=100*dt+.2,"clock control real elapsed slew bound");
    }
    require(!r->rates.empty()&&r->rates.back()<=48000*(1+1000.0/1000000),"clock control ppm limit");
    auto reset=std::make_shared<Record>();
    {nv::ClockThread<FakeClock>next_generation(FakeClock{reset});for(unsigned n=0;!next_generation.ready()&&n<1000;++n)std::this_thread::sleep_for(std::chrono::milliseconds(1));require(next_generation.ready(),"new generation nominal handshake");next_generation.request_stop();require(next_generation.join_for(500),"new generation joined");}
    require(reset->rates.front()==48000,"reset confirms nominal in new lifecycle generation");
    auto slow=std::make_shared<Record>();slow->blocked=true;
    nv::ClockThread<FakeClock>control(FakeClock{slow});
    {std::unique_lock<std::mutex>lock(slow->mutex);require(slow->cv.wait_for(lock,std::chrono::seconds(1),[&]{return slow->entered;}),"slow call entered");}
    control.request_stop();require(!control.join_for(10),"slow borrowed COM call cannot be released early");
    {std::lock_guard<std::mutex>lock(slow->mutex);slow->allow=true;slow->cv.notify_all();}
    require(control.join_for(500),"slow call joins after completion");
    require(control.applied_generation()==0,"invalidated generation cannot publish stale success");
    auto bad=std::make_shared<Record>();bad->fail_init=true;
    nv::ClockThread<FakeClock>failed(FakeClock{bad});
    require(failed.join_for(500)&&failed.failed()&&bad->rates.empty(),"COM init failure never calls borrowed pointer");
}
}
int main(){try{shutdown_eof();absolute_teardown();reliable_fault();cancellation_deadline();clock_ownership();std::cout<<"D01 EOF+shutdown/shared absolute teardown, D02 terminal/flood, R01 cancellation failures, D04 clock ownership/generation checks passed (fake, no audio)\n";return 0;}catch(const std::exception&e){std::cerr<<e.what()<<'\n';return 1;}}
