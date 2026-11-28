// SPDX-License-Identifier: GPL-3.0-or-later
#include "core.hpp"
#include <algorithm>
#include <cctype>
#include <limits>
#include <set>
#include <cstdio>

namespace nv {
std::size_t unicode_length(const std::string&s){
    std::size_t count=0;
    for(std::size_t i=0;i<s.size();++count){
        auto a=static_cast<unsigned char>(s[i++]);unsigned n=0;std::uint32_t value=0,minimum=0;
        if(a<0x80){continue;}
        if(a>=0xC2&&a<=0xDF){n=1;value=a&31;minimum=0x80;}
        else if(a>=0xE0&&a<=0xEF){n=2;value=a&15;minimum=0x800;}
        else if(a>=0xF0&&a<=0xF4){n=3;value=a&7;minimum=0x10000;}
        else throw Error("E_INVALID_ARGUMENT","Invalid UTF-8 scalar");
        if(i+n>s.size())throw Error("E_INVALID_ARGUMENT","Truncated UTF-8 scalar");
        while(n--){auto b=static_cast<unsigned char>(s[i++]);if((b&0xC0)!=0x80)throw Error("E_INVALID_ARGUMENT","Invalid UTF-8 continuation");value=(value<<6)|(b&63);}
        if(value<minimum||value>0x10FFFF||(value>=0xD800&&value<=0xDFFF))throw Error("E_INVALID_ARGUMENT","Invalid Unicode scalar");
    }
    return count;
}
json Error::value() const {
    char hex[11]{};std::snprintf(hex,sizeof(hex),"0x%08X",static_cast<unsigned>(static_cast<std::uint32_t>(hr)));
    std::string message=what();
    if(message.size()>128)message="Invalid request field or operation";
    return {{"code",code},{"message",message},{"retryable",retryable},{"hresult",has_hr?json(hex):json(nullptr)}};
}
std::string response_line(std::int64_t id,const json&result,const json&snapshot){
    auto text=json{{"v",1},{"id",id},{"ok",true},{"result",result}}.dump();
    if(text.size()>65536)text=json{{"v",1},{"id",id},{"ok",false},{"error",Error("E_INTERNAL","Response exceeds 65536 UTF-8 bytes.").value()},{"state",snapshot}}.dump();
    if(text.size()>65536)throw Error("E_INTERNAL","Snapshot exceeds protocol output budget");
    return text;
}
static void keys(const json& o,const std::set<std::string>& allowed) {
    if(!o.is_object()) throw Error("E_INVALID_ARGUMENT","Expected an object");
    for(auto it=o.begin();it!=o.end();++it) if(!allowed.count(it.key())) throw Error("E_INVALID_ARGUMENT","Unexpected field: "+it.key());
    if(o.size()!=allowed.size()) throw Error("E_INVALID_ARGUMENT","Missing required field");
}
json strict_json(const std::string& line) {
    if(line.size()>65536) throw Error("E_INVALID_ARGUMENT","Line exceeds 64 KiB");
    if(line.compare(0,3,"\xEF\xBB\xBF")==0)throw Error("E_INVALID_ARGUMENT","UTF-8 BOM is not permitted");
    json j;
    try {
        // Duplicate keys are rejected too; do not permit last-value-wins ambiguity.
        std::vector<std::set<std::string>> stack;
        j=json::parse(line,[&](int, json::parse_event_t event,json& parsed){
            if(event==json::parse_event_t::object_start) stack.emplace_back();
            if(event==json::parse_event_t::key && !stack.back().insert(parsed.get<std::string>()).second)
                throw Error("E_INVALID_ARGUMENT","Duplicate JSON key");
            if(event==json::parse_event_t::object_end) stack.pop_back();
            return true;
        });
    } catch(const Error&){throw;} catch(const json::exception&){throw Error("E_INVALID_ARGUMENT","Invalid UTF-8 or JSON");}
    return j;
}
std::int64_t safe_id(const json&j){
    if(!j.is_object()||!j.contains("id")||!j["id"].is_number_integer()||
       (j["id"].is_number_unsigned()&&j["id"].get<std::uint64_t>()>9007199254740991ULL)||
       j["id"].get<std::int64_t>()<=0||j["id"].get<std::int64_t>()>9007199254740991LL)
        throw Error("E_INVALID_ARGUMENT","Unsafe request ID");
    return j["id"].get<std::int64_t>();
}
Request parse_request(const std::string& line) {
    auto j=strict_json(line);
    auto id=safe_id(j);
    keys(j,{"v","id","method","params"});
    if(!j["v"].is_number_integer() || j["v"]!=1) throw Error("E_PROTOCOL_VERSION","Expected protocol v1");
    if(!j["method"].is_string()) throw Error("E_INVALID_ARGUMENT","method must be a string");
    Request r{id,j["method"].get<std::string>(),j["params"]};
    std::set<std::string> p;
    if(r.method=="start") p={"mic_id","output_id"};
    else if(r.method=="mic") p={"id"};
    else if(r.method=="intensity") p={"value"};
    else if(!std::set<std::string>{"hello","devices","status","on","off","toggle","reconnect","stop","doctor","shutdown"}.count(r.method))
        throw Error("E_INVALID_ARGUMENT","Unknown method");
    keys(r.params,p);
    for(const auto& k:p) {
        if(k=="value") {
            if(!r.params[k].is_number()) throw Error("E_INVALID_ARGUMENT","intensity must be numeric");
            auto x=r.params[k].get<double>();
            if(!std::isfinite(x)||x<0||x>1) throw Error("E_INVALID_ARGUMENT","intensity outside [0,1]");
        } else {
            if(!r.params[k].is_string()) throw Error("E_INVALID_ARGUMENT","Device ID must be a string");
            auto s=r.params[k].get<std::string>();
            if(s.empty()||unicode_length(s)>4096||s.find('\0')!=std::string::npos) throw Error("E_INVALID_ARGUMENT","Invalid device ID");
        }
    }
    return r;
}
json State::value() const {
    return {{"revision",revision},{"phase",phase},{"available",available},{"source_connected",source_connected},
        {"output_connected",output_connected},{"enabled",enabled()},{"effect_requested",effect_requested},
        {"intensity",intensity},{"last_positive_intensity",last_positive},{"mic_id",mic_id.empty()?json(nullptr):json(mic_id)},
        {"output_id",output_id.empty()?json(nullptr):json(output_id)},
        {"processing",{{"rate_hz",rate},{"frame_samples",frame},{"channels",channels},{"dry_delay_samples",dry_delay}}},
        {"formats",{{"capture_mix_rate_hz",capture_rate?json(capture_rate):json(nullptr)},{"render_mix_rate_hz",render_rate?json(render_rate):json(nullptr)},{"client_rate_hz",rate}}},
        {"metrics",{{"queued_ms",queued_ms},{"underruns",underruns},{"overruns",overruns},{"discontinuities",discontinuities},{"clock_adjust_ppm",ppm}}},
        {"error",error},{"warnings",warnings}};
}
void State::require_running() const {
    if(mic_id.empty()||phase=="idle"||phase=="stopping") throw Error("E_NOT_RUNNING","start must select devices first");
}
void State::set_intensity(double x) {
    require_running();
    if(!std::isfinite(x)||x<0||x>1) throw Error("E_INVALID_ARGUMENT","intensity outside [0,1]");
    intensity=x;effect_requested=x>0;if(x>0)last_positive=x;
}
void State::on(){set_intensity(last_positive);}
void State::off(){set_intensity(0);}
json Device::value() const {return {{"id",id},{"name",name},{"flow",flow},{"active",active},{"channels",channels},{"mix_rate_hz",mix_rate},{"container_id",container.empty()?json(nullptr):json(container)},{"blocked_reason",blocked.empty()?json(nullptr):json(blocked)}};}
static std::string lower(std::string s){for(auto&c:s)c=static_cast<char>(std::tolower(static_cast<unsigned char>(c)));return s;}
void classify_devices(std::vector<Device>& ds) {
    // Friendly names alone are not proof: require the endpoint AND device interface
    // descriptions of the external VB-Audio driver and a non-null container GUID.
    for(auto&d:ds){
        auto n=lower(d.name),i=lower(d.interface_name);
        d.cable=d.flow=="render" && n.rfind("cable input (vb-audio virtual cable",0)==0 &&
            i.find("vb-audio virtual cable")!=std::string::npos && !d.container.empty() && d.container!="{00000000-0000-0000-0000-000000000000}";
        if(d.flow=="render"&&!d.cable) d.blocked="E_OUTPUT_UNVERIFIED";
        if(d.flow=="capture" && (n.find("cable output")!=std::string::npos||n.find("loopback")!=std::string::npos||n.find("stereo mix")!=std::string::npos||n.find("what u hear")!=std::string::npos)) d.blocked="E_FEEDBACK_SOURCE";
    }
    for(auto&d:ds)if(d.flow=="capture")for(const auto&o:ds)if(o.cable&&!d.container.empty()&&d.container==o.container)d.blocked="E_FEEDBACK_SOURCE";
}
void validate_pair(const std::vector<Device>& ds,const std::string& mic,const std::string& output) {
    const Device* m=nullptr;const Device* o=nullptr;bool cable=false;
    for(const auto&d:ds){if(d.flow=="capture"&&d.id==mic)m=&d;if(d.flow=="render"&&d.id==output)o=&d;cable|=d.cable&&d.active;}
    if(!cable)throw Error("E_CABLE_MISSING","Verified active VB-CABLE CABLE Input not found",true);
    if(!o||!o->cable||!o->blocked.empty())throw Error("E_OUTPUT_UNVERIFIED","Selected output is not verified VB-CABLE");
    if(!m)throw Error("E_MIC_NOT_FOUND","Selected microphone was not found",true);
    if(!m->blocked.empty()||(!m->container.empty()&&m->container==o->container))throw Error("E_FEEDBACK_SOURCE","Capture source would feed back");
    if(!m->active||!o->active)throw Error("E_DEVICE_DISCONNECTED","Selected device is inactive",true);
    if(m->channels<1||m->channels>2||o->channels<1||o->channels>2||m->channels>o->channels)throw Error("E_FORMAT_UNSUPPORTED","Only mono/stereo; stereo to mono is not supported");
}
bool Fifo::push(const float*x,unsigned n){if(n>space())return false;for(unsigned i=0;i<n;++i)for(unsigned c=0;c<channels_;++c)data_[((read_+size_+i)%4800)*channels_+c]=x[i*channels_+c];size_+=n;return true;}
unsigned Fifo::pop(float*out,unsigned n){unsigned taken=std::min(n,size_);for(unsigned i=0;i<n;++i)for(unsigned c=0;c<channels_;++c)out[i*channels_+c]=i<taken?data_[((read_+i)%4800)*channels_+c]:0;read_=(read_+taken)%4800;size_-=taken;return taken;}
double ClockControl::update(double q,double dt){
    // Positive occupancy error -> faster render. PI, anti-windup, bounded slew.
    const double e=q-960;
    integral=std::clamp(integral+e*dt*0.35,-900.0,900.0);
    double target=std::clamp(e*0.8+integral,-1000.0,1000.0);
    ppm+=std::clamp(target-ppm,-100*dt,100*dt);return ppm;
}
}
