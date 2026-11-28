// SPDX-License-Identifier: GPL-3.0-or-later
#include "dsp.hpp"
#include <algorithm>
#include <numeric>
namespace nv {
Calibration calibrate(NoiseApi& api,std::vector<float>*fixture_input,std::vector<float>*fixture_output){
    constexpr unsigned count=frame*80;
    std::vector<float> in(count),out(count);
    std::uint32_t seed=0x94d3a7b1;
    float filtered=0;
    for(auto&x:in){seed^=seed<<13;seed^=seed>>17;seed^=seed<<5;float n=(static_cast<double>(seed)/4294967295.0*2-1)*10000;filtered=0.65f*filtered+0.35f*n;x=filtered;}
    void* state=api.create();if(!state)throw Error("E_RNNOISE_ABI","RNNoise create(NULL) failed");
    try{for(unsigned i=0;i<count;i+=frame)api.process(state,out.data()+i,in.data()+i);}
    catch(...){api.destroy(state);throw;}
    api.destroy(state);
    for(auto x:out)if(!std::isfinite(x))throw Error("E_RNNOISE_ABI","RNNoise synthetic fixture produced non-finite output");
    double best=-1,second=-1;unsigned lag=0;
    // Search every sample; no hard-coded 960 assumption. Ignore startup transient.
    for(unsigned d=0;d<=1920;++d){
        double xy=0,xx=0,yy=0;
        for(unsigned i=frame*12;i<count;++i){double x=in[i-d],y=out[i];xy+=x*y;xx+=x*x;yy+=y*y;}
        double c=xy/std::sqrt(std::max(1e-30,xx*yy));
        if(c>best){second=best;best=c;lag=d;}else second=std::max(second,c);
    }
    if(best<0.45||best-second<0.025)throw Error("E_RNNOISE_ABI","DSP alignment fixture is weak or ambiguous; refusing unaligned dry/wet");
    if(fixture_input)*fixture_input=std::move(in);
    if(fixture_output)*fixture_output=std::move(out);
    return {lag,best};
}
Dsp::Dsp(NoiseApi&a,unsigned c,unsigned o,unsigned d):api_(a),channels_(c),output_channels_(o),delay_(d){
    if(c<1||c>2||o<c||o>2||d>1920)throw Error("E_FORMAT_UNSUPPORTED","Unsupported DSP channel layout/delay");
    try{reset();}catch(...){for(auto&s:states_)if(s){api_.destroy(s);s=nullptr;}throw;}
}
Dsp::~Dsp(){for(auto s:states_)if(s)api_.destroy(s);}
void Dsp::reset(){
    for(auto&s:states_){if(s)api_.destroy(s);s=nullptr;}
    for(unsigned c=0;c<channels_;++c){states_[c]=api_.create();if(!states_[c])throw Error("E_RNNOISE_ABI","RNNoise state allocation failed");}
    for(auto&d:dry_)d.fill(0);
    pos_=0;mix_=0;ramp_=frame;step_=target_/frame;
}
void Dsp::target(double v){if(!std::isfinite(v)||v<0||v>1)throw Error("E_INVALID_ARGUMENT","Invalid DSP mix");target_=v;step_=(v-mix_)/frame;ramp_=frame;}
bool Dsp::process(const float*in,float*out) noexcept {
    try{
        for(unsigned i=0;i<frame;++i)for(unsigned c=0;c<channels_;++c){float x=in[i*channels_+c];if(!std::isfinite(x))throw 0;input_[c][i]=x*32768.0f;if(!std::isfinite(input_[c][i]))throw 0;}
        // Always advance RNNoise, even at zero mix; never a hidden bypass.
        for(unsigned c=0;c<channels_;++c)api_.process(states_[c],wet_[c].data(),input_[c].data());
        for(unsigned i=0;i<frame;++i){
            if(ramp_){mix_+=step_;if(!--ramp_)mix_=target_;}
            for(unsigned c=0;c<channels_;++c){
                const auto at=(pos_+1921-delay_)%1921;
                dry_[c][pos_]=input_[c][i]/32768.0f;
                float w=wet_[c][i]/32768.0f,d=dry_[c][at];
                if(!std::isfinite(w))throw 0;
                float y=static_cast<float>(d*(1-mix_)+w*mix_);
                if(!std::isfinite(y))throw 0;
                // Explicit normalized-float clipping, not gain or loudness adjustment.
                out[i*output_channels_+c]=std::clamp(y,-1.0f,1.0f);
                if(channels_==1&&output_channels_==2)out[i*2+1]=out[i*2];
            }
            pos_=(pos_+1)%1921;
        }
        return true;
    }catch(...){std::fill(out,out+frame*output_channels_,0);return false;}
}
}
