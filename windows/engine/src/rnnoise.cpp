// SPDX-License-Identifier: GPL-3.0-or-later
#include "windows.hpp"
#include <cstring>
namespace nv {
template<class T>T symbol(HMODULE module,const char*name){
    auto address=GetProcAddress(module,name);T result=nullptr;
    static_assert(sizeof(result)==sizeof(address),"Function pointer size mismatch");
    std::memcpy(&result,&address,sizeof(result));return result;
}
Rnnoise::Rnnoise(){
    auto path=executable_dir()/L"native"/L"rnnoise.dll";
    if(!std::filesystem::is_regular_file(path))throw Error("E_DLL_MISSING","native/rnnoise.dll is missing");
    // Absolute path and explicit dependency search. Never CWD, PATH or model files.
    module_=LoadLibraryExW(path.c_str(),nullptr,LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR|LOAD_LIBRARY_SEARCH_SYSTEM32);
    if(!module_)throw Error("E_DLL_INVALID","Cannot load packaged RNNoise DLL/dependencies",false,GetLastError(),true);
    try{
        auto frame_size=symbol<FrameSize>(module_,"rnnoise_get_frame_size");
        create_=symbol<Create>(module_,"rnnoise_create");
        destroy_=symbol<Destroy>(module_,"rnnoise_destroy");
        process_=symbol<Process>(module_,"rnnoise_process_frame");
        if(!frame_size||!create_||!destroy_||!process_||frame_size()!=480)throw Error("E_RNNOISE_ABI","RNNoise exports/frame size do not match required cdecl ABI");
        void* s=create();if(!s)throw Error("E_RNNOISE_ABI","rnnoise_create(NULL) failed");destroy(s);
    }catch(...){FreeLibrary(module_);module_=nullptr;throw;}
}
Rnnoise::~Rnnoise(){if(module_)FreeLibrary(module_);}
}
