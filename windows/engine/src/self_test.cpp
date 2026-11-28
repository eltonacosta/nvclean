// SPDX-License-Identifier: GPL-3.0-or-later
#include "windows.hpp"
#include <bcrypt.h>
#include <algorithm>
#include <limits>

namespace nv {
std::string sha256(const void*data,std::size_t size){
    struct Provider {BCRYPT_ALG_HANDLE h=nullptr;~Provider(){if(h)BCryptCloseAlgorithmProvider(h,0);}}provider;
    struct Hash {BCRYPT_HASH_HANDLE h=nullptr;~Hash(){if(h)BCryptDestroyHash(h);}};
    auto require=[](NTSTATUS status){if(status<0)throw Error("E_INTERNAL","Windows SHA256 calculation failed");};
    require(BCryptOpenAlgorithmProvider(&provider.h,BCRYPT_SHA256_ALGORITHM,nullptr,0));
    DWORD object_size=0,got=0;require(BCryptGetProperty(provider.h,BCRYPT_OBJECT_LENGTH,reinterpret_cast<PUCHAR>(&object_size),sizeof(object_size),&got,0));
    // Buffer must outlive the BCrypt hash handle.
    std::vector<unsigned char> object(object_size);
    Hash hash;
    require(BCryptCreateHash(provider.h,&hash.h,object.data(),object_size,nullptr,0,0));
    auto* bytes=static_cast<const unsigned char*>(data);
    for(std::size_t at=0;at<size;){auto n=static_cast<ULONG>(std::min<std::size_t>(size-at,1048576));require(BCryptHashData(hash.h,const_cast<PUCHAR>(bytes+at),n,0));at+=n;}
    std::array<unsigned char,32> digest{};require(BCryptFinishHash(hash.h,digest.data(),static_cast<ULONG>(digest.size()),0));
    // Explicit destroy before releasing the object storage.
    BCryptDestroyHash(hash.h);hash.h=nullptr;
    static const char hex[]="0123456789abcdef";std::string result;result.reserve(64);
    for(auto b:digest){result+=hex[b>>4];result+=hex[b&15];}return result;
}
namespace {
std::string float_hash(const std::vector<float>&samples){
    static_assert(sizeof(float)==4&&std::numeric_limits<float>::is_iec559,"Requires IEEE float32");
    // Windows x64 is little-endian; hashes specify exact float32 LE bytes.
    return sha256(samples.data(),samples.size()*sizeof(float));
}
struct Measurement{bool finite=true;double peak=0,rms=0;};
Measurement measure(const std::vector<float>&samples){
    Measurement m;double sum=0;
    for(float x:samples){if(!std::isfinite(x)){m.finite=false;continue;}m.peak=std::max(m.peak,std::abs(static_cast<double>(x)));sum+=static_cast<double>(x)*x;}
    m.rms=std::sqrt(sum/std::max<std::size_t>(1,samples.size()));return m;
}
// Fixture is synthetic and deterministic, not a saved recording or real mic.
std::vector<float> fixture(unsigned channels,unsigned frames){
    std::vector<float> result(frames*channels);
    for(unsigned i=0;i<frames;++i)for(unsigned c=0;c<channels;++c){
        double t=static_cast<double>(i)/rate;
        double base=c?229:173;
        result[i*channels+c]=static_cast<float>(.18*std::sin(6.283185307179586*base*t)+.08*std::sin(6.283185307179586*base*2*t)+.04*std::sin(6.283185307179586*base*3*t));
    }
    return result;
}
json run_fixture(Rnnoise&api,unsigned channels,unsigned output_channels,unsigned delay,bool wet){
    constexpr unsigned samples=frame*32;
    auto input=fixture(channels,samples);
    std::vector<float> output(samples*output_channels),reference(samples*output_channels);
    Dsp dsp(api,channels,output_channels,delay);
    dsp.target(wet?1:0);
    std::array<void*,2> states{};
    struct Cleanup {Rnnoise&api;std::array<void*,2>&states;~Cleanup(){for(auto s:states)if(s)api.destroy(s);}}cleanup{api,states};
    if(wet)for(unsigned c=0;c<channels;++c){states[c]=api.create();if(!states[c])throw Error("E_RNNOISE_ABI","Reference RNNoise state allocation failed");}
    bool executed=true;
    std::array<float,frame> pcm{},direct{};
    for(unsigned pos=0;pos<samples;pos+=frame){
        executed&=dsp.process(input.data()+pos*channels,output.data()+pos*output_channels);
        if(wet){
            for(unsigned c=0;c<channels;++c){
                for(unsigned i=0;i<frame;++i)pcm[i]=input[(pos+i)*channels+c]*32768.0f;
                api.process(states[c],direct.data(),pcm.data());
                for(unsigned i=0;i<frame;++i){auto y=std::clamp(direct[i]/32768.0f,-1.0f,1.0f);reference[(pos+i)*output_channels+c]=y;if(channels==1&&output_channels==2)reference[(pos+i)*2+1]=y;}
            }
        }else{
            for(unsigned i=0;i<frame;++i)for(unsigned c=0;c<output_channels;++c)
                reference[(pos+i)*output_channels+c]=(pos+i>=delay)?input[(pos+i-delay)*channels+(channels==1?0:c)]:0;
        }
    }
    auto observed=measure(output),expected=measure(reference);
    double max_error=0;
    // Wet transition ramps for480 samples; after first frame compare every sample
    // against independent DLL calls with explicit float32 *32768 /32768 scaling.
    for(std::size_t i=(wet?frame*output_channels:0);i<output.size();++i)
        if(std::isfinite(output[i])&&std::isfinite(reference[i]))max_error=std::max(max_error,std::abs(static_cast<double>(output[i])-reference[i]));
    bool passed=executed&&observed.finite&&expected.finite&&max_error<=0.000001&&observed.peak<=1&&observed.rms>0.0000001;
    std::string name=wet?(channels==1?"wet-scale-mono":"wet-scale-stereo"):(channels==1?"bypass-mono-replica":"bypass-stereo");
    return {{"name",name},{"passed",passed},{"samples",samples},{"channels",channels},{"output_channels",output_channels},
        {"input_sha256",float_hash(input)},{"output_sha256",float_hash(output)},{"reference_sha256",float_hash(reference)},
        {"finite",observed.finite&&expected.finite},{"max_abs_error",max_error},{"tolerance",0.000001},{"peak",observed.peak},{"rms",observed.rms},
        {"detail",wet?"Independent real-DLL reference; normalized float32 *32768 then /32768; compare after480-sample ramp":"Delayed normalized dry samples compared sample-for-sample; real RNNoise remains warm in bypass"}};
}
}
json real_self_test(){
    json report={{"report_version",1},{"kind","rnnoise-real-offline"},{"engine_version",NVCLEAN_VERSION},{"ok",false},{"audio_captured",false},
        {"dll",{{"loaded",false}}},{"hash_encoding","SHA256 of IEEE754 float32 little-endian bytes (fixtures); raw DLL file bytes (DLL)"},
        {"processing",{{"rate_hz",rate},{"frame_samples",frame},{"channels",{1,2}},{"dry_delay_samples",nullptr}}},
        {"alignment",{{"measured",false},{"delay_samples",nullptr},{"correlation",nullptr},{"search_max_samples",1920}}},{"tests",json::array()}};
    try{
        Rnnoise api;report["dll"]=api.identity();
        std::vector<float>input,output;
        auto alignment=calibrate(api,&input,&output);auto measurements=measure(output);
        report["alignment"]={{"measured",true},{"delay_samples",alignment.delay},{"correlation",alignment.correlation},{"search_max_samples",1920},
            {"fixture_id","voiced-marker-v2"},{"reference_filter","rnnoise-v0.2-highpass"},{"distant_correlation",alignment.distant_correlation},
            {"distant_margin",alignment.correlation-alignment.distant_correlation},{"adjacent_margin",alignment.adjacent_margin},{"peak_exclusion_samples",8}};
        report["processing"]["dry_delay_samples"]=alignment.delay;
        report["tests"].push_back({{"name","alignment-real"},{"passed",measurements.finite},{"samples",input.size()},{"channels",1},{"output_channels",1},
            {"input_sha256",float_hash(input)},{"output_sha256",float_hash(output)},{"finite",measurements.finite},
            {"peak",measurements.peak},{"rms",measurements.rms},{"detail","voiced-marker-v2; v0.2 high-pass reference, correlation>=0.65, distant margin>=0.05 outside8samples, adjacent margin>=0.0001"}});
        for(unsigned channels:{1u,2u})report["tests"].push_back(run_fixture(api,channels,2,alignment.delay,false));
        for(unsigned channels:{1u,2u})report["tests"].push_back(run_fixture(api,channels,2,alignment.delay,true));
        bool ok=report["tests"].size()==5;
        for(const auto&test:report["tests"])ok&=test["passed"].get<bool>();
        report["ok"]=ok;
        if(!ok)report["error"]=Error("E_RNNOISE_ABI","Real DLL DSP fixture failed; see per-test measurements").value();
    }catch(const Error&e){report["error"]=e.value();}
    catch(const std::exception&){report["error"]=Error("E_INTERNAL","Real DSP self-test failed internally").value();}
    return report;
}
}
