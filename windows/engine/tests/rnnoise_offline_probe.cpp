// SPDX-License-Identifier: GPL-3.0-or-later
// Optional Linux verification against an explicitly supplied real RNNoise .so.
// No device API, capture, download or library installed by this test.
#include "dsp.hpp"
#include <dlfcn.h>
#include <iostream>
#include <cstring>
#include <algorithm>
namespace {
class RealNoise:public nv::NoiseApi{
    void*module_;
    using Create=void*(*)(void*);using Process=float(*)(void*,float*,const float*);using Destroy=void(*)(void*);
    Create create_;Process process_;Destroy destroy_;
    template<class T>T symbol(const char*name){T result;auto p=dlsym(module_,name);if(!p)throw std::runtime_error(name);std::memcpy(&result,&p,sizeof(result));return result;}
public:
    explicit RealNoise(const char*path):module_(dlopen(path,RTLD_NOW)){
        if(!module_)throw std::runtime_error(dlerror());
        create_=symbol<Create>("rnnoise_create");process_=symbol<Process>("rnnoise_process_frame");destroy_=symbol<Destroy>("rnnoise_destroy");
        if(symbol<int(*)()>("rnnoise_get_frame_size")()!=480)throw std::runtime_error("real frame mismatch");
    }
    ~RealNoise(){dlclose(module_);}
    void*create()override{return create_(nullptr);}void destroy(void*s)noexcept override{destroy_(s);}
    void process(void*s,float*out,const float*in)override{process_(s,out,in);}
};
}
int main(int argc,char**argv){
    if(argc!=2)return 2;
    try{
        RealNoise api(argv[1]);
        auto c=nv::calibrate(api);
        std::cout<<nv::json{{"library_executed",true},{"audio_captured",false},{"fixture_id","voiced-marker-v2"},
            {"delay_samples",c.delay},{"correlation",c.correlation},{"distant_correlation",c.distant_correlation},
            {"distant_margin",c.correlation-c.distant_correlation},{"adjacent_margin",c.adjacent_margin}}.dump()<<'\n';
        for(unsigned channels:{1u,2u})for(bool wet:{false,true}){
            nv::Dsp dsp(api,channels,2,c.delay);dsp.target(wet?1:0);
            std::array<void*,2>states{};for(unsigned ch=0;ch<channels;++ch)states[ch]=api.create();
            std::array<float,960>in{},out{};std::array<float,480>pcm{},reference{};
            std::vector<float>history(32*480*channels);
            double max_error=0,energy=0;
            for(unsigned block=0;block<32;++block){
                for(unsigned i=0;i<480;++i)for(unsigned ch=0;ch<channels;++ch){double t=double(block*480+i)/48000;double base=ch?229:173;in[i*channels+ch]=float(.18*std::sin(6.283185307179586*base*t)+.08*std::sin(6.283185307179586*base*2*t)+.04*std::sin(6.283185307179586*base*3*t));}
                std::copy(in.begin(),in.begin()+480*channels,history.begin()+block*480*channels);
                if(!dsp.process(in.data(),out.data()))throw std::runtime_error("real DSP non-finite");
                if(wet)for(unsigned ch=0;ch<channels;++ch){
                    for(unsigned i=0;i<480;++i)pcm[i]=in[i*channels+ch]*32768;
                    api.process(states[ch],reference.data(),pcm.data());
                    if(block)for(unsigned i=0;i<480;++i)max_error=std::max(max_error,std::abs(double(out[i*2+ch])-std::clamp(reference[i]/32768,-1.f,1.f)));
                }
                else for(unsigned i=0;i<480;++i)for(unsigned ch=0;ch<2;++ch){
                    auto pos=block*480+i;float expected=pos>=c.delay?history[(pos-c.delay)*channels+(channels==1?0:ch)]:0;
                    max_error=std::max(max_error,std::abs(double(out[i*2+ch])-expected));
                }
                for(auto x:out){if(!std::isfinite(x))throw std::runtime_error("nonfinite output");energy+=x*x;}
            }
            for(unsigned ch=0;ch<channels;++ch)api.destroy(states[ch]);
            if(max_error>1e-6||energy<=1e-14)throw std::runtime_error("real scale/silence failure");
            std::cout<<"real-library "<<(wet?"wet":"bypass")<<" channels="<<channels<<" max_abs_error="<<max_error<<" rms="<<std::sqrt(energy/(32*960))<<'\n';
        }
        return 0;
    }catch(const std::exception&e){std::cerr<<e.what()<<'\n';return 1;}
}
