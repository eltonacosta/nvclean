// SPDX-License-Identifier: GPL-3.0-or-later
#include "windows.hpp"
#include <cstring>
#include <fstream>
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
        std::wstring origin(32768,0);DWORD n=GetModuleFileNameW(module_,origin.data(),static_cast<DWORD>(origin.size()));
        if(!n||n>=origin.size())throw Error("E_DLL_INVALID","Cannot verify loaded DLL origin");
        origin.resize(n);
        if(!std::filesystem::equivalent(path,origin))throw Error("E_DLL_INVALID","Loaded DLL origin differs from packaged native/rnnoise.dll");
        auto frame_size=symbol<FrameSize>(module_,"rnnoise_get_frame_size");
        create_=symbol<Create>(module_,"rnnoise_create");
        destroy_=symbol<Destroy>(module_,"rnnoise_destroy");
        process_=symbol<Process>(module_,"rnnoise_process_frame");
        if(!frame_size||!create_||!destroy_||!process_||frame_size()!=480)throw Error("E_RNNOISE_ABI","RNNoise exports/frame size do not match required cdecl ABI");
        void* s=create();if(!s)throw Error("E_RNNOISE_ABI","rnnoise_create(NULL) failed");destroy(s);
    }catch(...){FreeLibrary(module_);module_=nullptr;throw;}
}
Rnnoise::~Rnnoise(){if(module_)FreeLibrary(module_);}
json Rnnoise::identity()const{
    std::wstring origin(32768,0);DWORD n=GetModuleFileNameW(module_,origin.data(),static_cast<DWORD>(origin.size()));
    if(!n||n>=origin.size())throw Error("E_DLL_INVALID","Cannot read loaded DLL origin");
    origin.resize(n);auto path=std::filesystem::path(origin);
    if(std::filesystem::file_size(path)>128*1024*1024)throw Error("E_DLL_INVALID","DLL exceeds identity hash budget");
    std::ifstream file(path,std::ios::binary);if(!file)throw Error("E_DLL_INVALID","Cannot hash loaded DLL file");
    std::vector<char> bytes((std::istreambuf_iterator<char>(file)),{});
    return {{"loaded",true},{"path",utf8(origin)},{"sha256",sha256(bytes.data(),bytes.size())},
        {"abi","cdecl"},{"model","builtin-default"},{"exports",{"rnnoise_get_frame_size","rnnoise_create","rnnoise_process_frame","rnnoise_destroy"}}};
}
}
