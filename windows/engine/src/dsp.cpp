// SPDX-License-Identifier: GPL-3.0-or-later
#include "dsp.hpp"
#include <algorithm>
#include <numeric>
namespace nv {
Calibration calibrate(NoiseApi& api,std::vector<float>*fixture_input,std::vector<float>*fixture_output){
    constexpr unsigned count=frame*80;
    std::vector<float> in(count),out(count);
    std::uint32_t seed=0x94d3a7b1;
    // Pure noise is deliberately removed by RNNoise and cannot identify delay
    // reliably. Synthetic voiced harmonics, nonstationary pitch/amplitude and a
    // deterministic broadband marker survive without a recorded speech fixture.
    constexpr double pi=3.14159265358979323846;
    for(unsigned i=0;i<count;++i){
        seed^=seed<<13;seed^=seed>>17;seed^=seed<<5;
        const double noise=(static_cast<double>(seed)/4294967295.0*2-1)*10000;
        const double t=static_cast<double>(i)/rate;
        const double phase=2*pi*(173*t+19/(2*pi*1.7)*(1-std::cos(2*pi*1.7*t)));
        double voiced=0;for(unsigned harmonic=1;harmonic<=12;++harmonic)voiced+=std::sin(phase*harmonic)/harmonic;
        in[i]=static_cast<float>(10000*voiced*(.6+.3*std::sin(2*pi*3.1*t))+.4*noise);
    }
    void* state=api.create();if(!state)throw Error("E_RNNOISE_ABI","RNNoise create(NULL) failed");
    try{for(unsigned i=0;i<count;i+=frame)api.process(state,out.data()+i,in.data()+i);}
    catch(...){api.destroy(state);throw;}
    api.destroy(state);
    for(auto x:out)if(!std::isfinite(x))throw Error("E_RNNOISE_ABI","RNNoise synthetic fixture produced non-finite output");
    // v0.2 applies this high-pass before frame analysis. Match that phase in
    // the correlation reference, NOT a time shift; raw reference biases peak by
    // about one sample. These pinned coefficients are not a measured delay.
    auto reference=in;float memory[2]={};
    for(auto&sample:reference){
        const float x=sample,y=x+memory[0];
        memory[0]=static_cast<float>(memory[1]+(-2.0*static_cast<double>(x)-(-1.99599f)*static_cast<double>(y)));
        memory[1]=static_cast<float>(static_cast<double>(x)-.99600f*static_cast<double>(y));sample=y;
    }
    double best=-1,second=-1;unsigned lag=0;
    std::array<double,1921> correlations{};
    // Search every sample; no hard-coded 960 assumption. Ignore startup transient.
    for(unsigned d=0;d<=1920;++d){
        double xy=0,xx=0,yy=0;
        for(unsigned i=frame*12;i<count;++i){double x=reference[i-d],y=out[i];xy+=x*y;xx+=x*x;yy+=y*y;}
        double c=xy/std::sqrt(std::max(1e-30,xx*yy));
        correlations[d]=c;
        if(c>best){second=best;best=c;lag=d;}else second=std::max(second,c);
    }
    // Neighboring lags belong to the same smooth peak, not an independent
    // ambiguity. Still require a unique sample peak AND separation from distant
    // peaks (including voiced pitch aliases). No hard-coded delay acceptance.
    double distant=-1;
    for(unsigned d=0;d<correlations.size();++d)if(std::abs(static_cast<int>(d)-static_cast<int>(lag))>8)distant=std::max(distant,correlations[d]);
    if(!std::isfinite(best)||best<.65||best-distant<.05||best-second<.0001)
        throw Error("E_RNNOISE_ABI","Voiced-marker alignment fixture is weak or ambiguous; refusing unaligned dry/wet");
    if(fixture_input)*fixture_input=std::move(in);
    if(fixture_output)*fixture_output=std::move(out);
    return {lag,best,distant,best-second};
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
