// SPDX-License-Identifier: GPL-3.0-or-later
#include "core.hpp"
#include "dsp.hpp"
#include <algorithm>
#include <iostream>
#include <limits>
#include <memory>
#include <filesystem>
#include <fstream>
#include <chrono>

namespace {
unsigned assertions=0;
void expect(bool x,const char*message){++assertions;if(!x)throw std::runtime_error(message);}
template<class F>void error(F f,const char*code){try{f();throw std::runtime_error("Expected error was not thrown");}catch(const nv::Error&e){expect(e.code==code,"Unexpected error code");}}
struct FakeNoise: nv::NoiseApi {
    struct State{std::array<float,960>history{};unsigned position=0;};
    unsigned created=0,destroyed=0,processed=0,delay=960;bool nan=false,mute=false;
    void*create()override{++created;return new State;}
    void destroy(void*s)noexcept override{++destroyed;delete static_cast<State*>(s);}
    void process(void*ptr,float*out,const float*in)override{
        ++processed;auto&s=*static_cast<State*>(ptr);
        for(unsigned i=0;i<480;++i){float x=in[i];out[i]=nan?std::numeric_limits<float>::quiet_NaN():mute?0:s.history[s.position];s.history[s.position]=x;s.position=(s.position+1)%delay;}
    }
};
void protocol(){
    using namespace nv;
    expect(parse_request(R"({"v":1,"id":1,"method":"hello","params":{}})").method=="hello","hello parse");
    for(auto method:{"hello","devices","status","on","off","toggle","reconnect","stop","doctor","shutdown"}){
        json j={{"v",1},{"id",2},{"method",method},{"params",json::object()}};
        expect(parse_request(j.dump()).method==method,"all empty-param methods");
        j["params"]["extra"]=true;error([&]{parse_request(j.dump());},"E_INVALID_ARGUMENT");
    }
    for(auto text:{R"({"v":1,"id":1,"method":"hello","params":{},"x":1})",R"({"v":1,"id":1,"method":"intensity","params":{"value":NaN}})",
                  R"({"v":1,"id":1,"method":"intensity","params":{"value":1e999}})",R"({"v":1,"id":1,"method":"intensity","params":{"value":true}})",
                  R"({"v":1,"id":1,"method":"intensity","params":{"value":-0.01}})",R"({"v":1,"id":1,"method":"intensity","params":{"value":1.01}})",
                  R"({"v":1,"id":1,"id":2,"method":"hello","params":{}})",R"({"v":1,"id":1.0,"method":"hello","params":{}})",
                  R"({"v":1,"id":9007199254740992,"method":"hello","params":{}})",R"({"v":1,"id":0,"method":"hello","params":{}})",
                  R"({"v":1,"id":-1,"method":"hello","params":{}})",R"({"v":1,"id":1,"method":"mic","params":{"id":""}})"})
        error([&]{parse_request(text);},"E_INVALID_ARGUMENT");
    error([&]{parse_request(R"({"v":2,"id":1,"method":"hello","params":{}})");},"E_PROTOCOL_VERSION");
    error([&]{parse_request(std::string(65537,' '));},"E_INVALID_ARGUMENT");
    error([&]{strict_json("\xEF\xBB\xBF{}");},"E_INVALID_ARGUMENT");
    error([&]{strict_json(std::string("{\"x\":\"")+char(0xff)+"\"}");},"E_INVALID_ARGUMENT");
    expect(parse_request(R"({"v":1,"id":9007199254740991,"method":"intensity","params":{"value":0.6}})").params["value"]==0.6,"max safe id");
    expect(Error("E_ACCESS_DENIED","test",false,static_cast<std::int32_t>(0x80070005),true).value()["hresult"]=="0x80070005","HRESULT formatting");
    auto large=json{{"capture",json::array()},{"render",json::array()}};
    for(int i=0;i<17;++i)large["capture"].push_back({{"id",std::string(4096,'x')}});
    auto compact=json::parse(response_line(42,large,State{}.value()));
    expect(!compact["ok"]&&compact["id"]==42&&compact["error"]["code"]=="E_INTERNAL"&&compact["error"]["message"]=="Response exceeds 65536 UTF-8 bytes.","oversize complete response fallback");
    expect(compact["state"]==State{}.value(),"oversize preserves complete snapshot");
    expect(response_line(1,State{}.value(),State{}.value()).size()<=65536,"ordinary response bounded");
}
void domain(){
    using namespace nv;State s;
    expect(s.phase=="idle"&&!s.enabled()&&!s.available,"initial state");
    error([&]{s.on();},"E_NOT_RUNNING");error([&]{s.off();},"E_NOT_RUNNING");error([&]{s.set_intensity(.5);},"E_NOT_RUNNING");
    s.phase="running";s.mic_id="fixture-mic";s.output_id="fixture-cable";s.available=true;
    s.on();expect(s.enabled()&&s.intensity==1,"on default");s.set_intensity(.6);s.off();expect(!s.enabled()&&s.intensity==0&&s.last_positive==.6,"off retains last mix");s.on();expect(s.intensity==.6,"on restore");
    s.phase="waiting_device";s.available=false;s.set_intensity(.8);expect(!s.enabled()&&s.effect_requested,"waiting accepts request but no availability");
    error([&]{s.set_intensity(std::numeric_limits<double>::infinity());},"E_INVALID_ARGUMENT");
    Device cable{"cable","CABLE Input (VB-Audio Virtual Cable)","render","cable-container","VB-Audio Virtual Cable","",true,false,2,48000};
    Device mic{"mic","Fixture Microphone","capture","physical-container","Fixture interface","",true,false,1,44100};
    Device loop{"loop","CABLE Output (VB-Audio Virtual Cable)","capture","cable-container","VB-Audio Virtual Cable","",true,false,2,48000};
    std::vector<Device> ds={mic,loop,cable};classify_devices(ds);validate_pair(ds,"mic","cable");expect(ds[2].cable,"strict cable recognized");
    error([&]{validate_pair(ds,"loop","cable");},"E_FEEDBACK_SOURCE");error([&]{validate_pair(ds,"missing","cable");},"E_MIC_NOT_FOUND");
    ds[0].channels=2;ds[2].channels=1;error([&]{validate_pair(ds,"mic","cable");},"E_FORMAT_UNSUPPORTED");
    ds[2].active=false;error([&]{validate_pair(ds,"mic","cable");},"E_CABLE_MISSING");
    ds[2].active=true;ds[2].interface_name="renamed speaker";ds[2].blocked.clear();classify_devices(ds);expect(!ds[2].cable,"name alone not sufficient");
}
void fifo(){
    using namespace nv;Fifo f;f.reset(2);std::array<float,9600>a{},b{};
    for(unsigned i=0;i<a.size();++i)a[i]=static_cast<float>(i);
    for(unsigned n:{1,127,441,480,512,1024}){
        expect(f.push(a.data(),n),"FIFO push arbitrary packet");expect(f.pop(b.data(),n)==n,"FIFO pop packet");expect(std::equal(a.begin(),a.begin()+n*2,b.begin()),"FIFO interleaved channels");
    }
    expect(f.push(a.data(),4800),"FIFO ceiling");expect(!f.push(a.data(),1),"overflow rejected");expect(f.size()==4800,"overflow never extends queue");
    f.reset(2);std::fill(b.begin(),b.end(),1);expect(f.pop(b.data(),480)==0,"underrun empty");expect(std::all_of(b.begin(),b.begin()+960,[](float x){return x==0;}),"underrun silence");
    Spsc<int,2> q;int x=0;expect(q.push(1)&&q.push(2)&&!q.push(3),"command queue bounded");expect(q.pop(x)&&x==1&&q.pop(x)&&x==2&&!q.pop(x),"command queue ordering");
}
void dsp(){
    using namespace nv;FakeNoise api;
    auto c=calibrate(api);expect(c.delay==960&&c.correlation>.99,"fake calibration not a real RNNoise proof");
    api.delay=480;expect(calibrate(api).delay==480,"alignment searches lag rather than accepting hard-coded960");api.delay=960;
    api.mute=true;error([&]{calibrate(api);},"E_RNNOISE_ABI");api.mute=false;
    api.nan=true;error([&]{calibrate(api);},"E_RNNOISE_ABI");api.nan=false;
    {
        Dsp d(api,1,2,c.delay);std::array<float,480>in{};std::array<float,960>out{};
        std::fill(in.begin(),in.end(),.25f);
        expect(d.process(in.data(),out.data()),"bypass frame1");expect(out[0]==0,"dry delay initial silence");
        d.process(in.data(),out.data());d.process(in.data(),out.data());expect(out[0]==.25f&&out[1]==.25f,"normalized bypass mono replicated");
        expect(api.processed>=83,"RNNoise advances while bypassed");
        d.target(1);d.process(in.data(),out.data());expect(std::abs(out[958]-.25f)<1e-6,"mix ramp aligns dry/wet");
        api.nan=true;expect(!d.process(in.data(),out.data()),"NaN fatal even if bypass requested");expect(std::all_of(out.begin(),out.end(),[](float x){return x==0;}),"NaN whole frame silence");api.nan=false;
        in[2]=std::numeric_limits<float>::infinity();expect(!d.process(in.data(),out.data()),"non-finite input fatal");
    }
    {
        Dsp d(api,2,2,960);d.target(1);std::array<float,960>in{},out{};
        for(unsigned i=0;i<480;++i){in[2*i]=.1f;in[2*i+1]=-.2f;}
        for(unsigned i=0;i<4;++i)d.process(in.data(),out.data());
        expect(std::abs(out[0]-.1f)<1e-6&&std::abs(out[1]+.2f)<1e-6,"stereo independent state");
        d.reset();d.process(in.data(),out.data());expect(out[0]==0,"reset discards stale dry/DSP");
    }
    expect(api.created==api.destroyed,"DSP states released");error([&]{Dsp d(api,2,1,960);},"E_FORMAT_UNSUPPORTED");
}
void clocks(){
    using namespace nv;
    for(double drift:{-500.0,500.0}){
        ClockControl c;double q=960,old=0,max_error=0;
        for(unsigned i=0;i<1800*20;++i){double dt=.05;double ppm=c.update(q,dt);expect(std::abs(ppm)<=1000.00001,"clock bound");expect(std::abs(ppm-old)<=100*dt+.00001,"slew <=100ppm/s");old=ppm;q+=48000*dt*(drift-ppm)/1e6;max_error=std::max(max_error,std::abs(q-960));expect(q>0&&q<4800,"30-minute drift simulation bounded FIFO");}
        expect(std::abs(c.ppm-drift)<1,"clock converges +/-500ppm");expect(max_error<600,"transient bounded");
        std::cout<<"clock fixture drift="<<drift<<"ppm simulated=1800s final="<<c.ppm<<"ppm max_error_frames="<<max_error<<'\n';
    }
}
void config(){
    using namespace nv;auto c=parse_config(encode_config({"fixture-mic","fixture-output",.6}));expect(c.mic_id=="fixture-mic"&&c.last_positive==.6,"config roundtrip");
    for(auto s:{"{}",R"({"schema_version":1,"mic_id":null,"output_id":null,"last_positive_intensity":0})",R"({"schema_version":1,"mic_id":null,"output_id":null,"last_positive_intensity":1,"on":true})","invalid"})error([&]{parse_config(s);},"E_CONFIG_INVALID");
    auto path=std::filesystem::temp_directory_path()/("nvclean-config-fixture-"+std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()));
    std::filesystem::create_directory(path);
    {std::ofstream file(path/"config.json",std::ios::binary);file<<encode_config(c);}
    {std::ifstream file(path/"config.json",std::ios::binary);std::string s((std::istreambuf_iterator<char>(file)),{});expect(parse_config(s).last_positive==.6,"isolated fixture read");}
    std::filesystem::remove(path/"config.json");std::filesystem::remove(path);
}
void unicode_ids(){
    using namespace nv;std::string emoji="\xF0\x9F\x8E\xA4";
    auto check_id=[&](std::string id,bool valid){
        auto line=json{{"v",1},{"id",1},{"method","mic"},{"params",{{"id",id}}}}.dump();
        auto config=json{{"schema_version",1},{"mic_id",id},{"output_id",nullptr},{"last_positive_intensity",1}}.dump();
        if(valid){expect(parse_request(line).params["id"]==id,"Unicode scalar ID preserved");expect(parse_config(config).mic_id==id,"config same Unicode limit");}
        else{error([&]{parse_request(line);},"E_INVALID_ARGUMENT");error([&]{parse_config(config);},"E_CONFIG_INVALID");}
    };
    check_id(std::string(4096,'a'),true);check_id(std::string(4097,'a'),false);
    std::string many;for(unsigned i=0;i<4096;++i)many+=emoji;
    check_id(many,true);check_id(many+emoji,false);
    check_id(std::string(2048,'a')+many.substr(0,2048*4),true);
    error([&]{unicode_length("\xED\xA0\x80");},"E_INVALID_ARGUMENT");
    error([&]{unicode_length("\xC0\xAF");},"E_INVALID_ARGUMENT");
    error([&]{parse_request(R"({"v":1,"id":1,"method":"mic","params":{"id":"\ud800"}})");},"E_INVALID_ARGUMENT");
}
}
int main(int argc,char**argv){
    if(argc==2&&std::string(argv[1])=="--fixtures"){
        using namespace nv;
        auto s=State{}.value();
        std::cout<<response_line(1,s,s)<<'\n';
        std::cout<<json{{"v",1},{"event","state"},{"seq",1},{"state",s}}.dump()<<'\n';
        std::cout<<json{{"v",1},{"id",2},{"ok",false},{"error",Error("E_ACCESS_DENIED","Fictional fixture",false,static_cast<std::int32_t>(0x80070005),true).value()},{"state",s}}.dump()<<'\n';
        State running;running.phase="running";running.available=running.source_connected=running.output_connected=true;running.mic_id="fixture-mic";running.output_id="fixture-cable";running.channels=2;running.capture_rate=44100;running.render_rate=48000;running.dry_delay=960;running.on();
        std::cout<<response_line(3,running.value(),running.value())<<'\n';
        return 0;
    }
    try{protocol();domain();fifo();dsp();clocks();config();unicode_ids();std::cout<<assertions<<" assertions passed; fake DSP != real DLL/audio validation\n";return 0;}catch(const std::exception&e){std::cerr<<"FAILED after "<<assertions<<": "<<e.what()<<'\n';return 1;}
}
