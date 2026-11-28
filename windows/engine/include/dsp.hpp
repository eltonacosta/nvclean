// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "core.hpp"
#include <memory>
namespace nv {
struct NoiseApi {
    virtual ~NoiseApi()=default;
    virtual void* create()=0;
    virtual void destroy(void*) noexcept=0;
    virtual void process(void*,float* out,const float* in)=0;
};
struct Calibration {
    unsigned delay=0;
    double correlation=0,distant_correlation=0,adjacent_margin=0;
};
// Synthetic deterministic fixture, never captures audio. Reject ambiguous results.
Calibration calibrate(NoiseApi& api,std::vector<float>*fixture_input=nullptr,std::vector<float>*fixture_output=nullptr);
class Dsp {
    NoiseApi& api_;
    std::array<void*,2> states_{};
    std::array<std::array<float,frame>,2> input_{},wet_{};
    std::array<std::array<float,1921>,2> dry_{};
    unsigned channels_,output_channels_,delay_,pos_=0;
    double mix_=0,target_=0,step_=0;
    unsigned ramp_=0;
public:
    Dsp(NoiseApi& api,unsigned channels,unsigned output_channels,unsigned delay);
    ~Dsp();
    Dsp(const Dsp&)=delete;Dsp&operator=(const Dsp&)=delete;
    void reset();
    void target(double value);
    // Exactly 480 interleaved frames. false -> silence; caller MUST stop streams.
    bool process(const float* input,float* output) noexcept;
};
}
