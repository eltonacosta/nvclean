// SPDX-License-Identifier: GPL-3.0-or-later
#include <initguid.h>
#include "windows.hpp"
#include <functiondiscoverykeys_devpkey.h>
#include <devpkey.h>
#include <ks.h>
#include <ksmedia.h>
#include <sddl.h>
#include <fstream>
#include <iterator>

namespace nv {
Apartment::Apartment(){check(CoInitializeEx(nullptr,COINIT_MULTITHREADED),"COM initialization");}
Apartment::~Apartment(){CoUninitialize();}
void check(HRESULT h,const char* context){
    if(SUCCEEDED(h))return;
    const char*c="E_INTERNAL";bool retry=false;
    if(h==E_ACCESSDENIED||h==AUDCLNT_E_ENDPOINT_CREATE_FAILED){c="E_ACCESS_DENIED";}
    else if(h==AUDCLNT_E_DEVICE_IN_USE){c="E_DEVICE_BUSY";retry=true;}
    else if(h==AUDCLNT_E_DEVICE_INVALIDATED||h==AUDCLNT_E_SERVICE_NOT_RUNNING||h==HRESULT_FROM_WIN32(ERROR_NOT_FOUND)){c="E_DEVICE_DISCONNECTED";retry=true;}
    else if(h==AUDCLNT_E_UNSUPPORTED_FORMAT||h==AUDCLNT_E_INVALID_STREAM_FLAG||h==E_INVALIDARG){c="E_FORMAT_UNSUPPORTED";}
    throw Error(c,context,retry,static_cast<std::int32_t>(h),true);
}
std::wstring wide(const std::string&s){
    if(s.empty())return {};
    int n=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,s.data(),static_cast<int>(s.size()),nullptr,0);
    if(!n)throw Error("E_INVALID_ARGUMENT","Invalid UTF-8");
    std::wstring w(n,0);MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,s.data(),static_cast<int>(s.size()),w.data(),n);return w;
}
std::string utf8(const std::wstring&s){
    if(s.empty())return {};
    int n=WideCharToMultiByte(CP_UTF8,WC_ERR_INVALID_CHARS,s.data(),static_cast<int>(s.size()),nullptr,0,nullptr,nullptr);
    if(!n)throw Error("E_INTERNAL","Invalid UTF-16 device property");
    std::string out(n,0);WideCharToMultiByte(CP_UTF8,WC_ERR_INVALID_CHARS,s.data(),static_cast<int>(s.size()),out.data(),n,nullptr,nullptr);return out;
}
std::filesystem::path executable_dir(){
    std::wstring p(32768,0);DWORD n=GetModuleFileNameW(nullptr,p.data(),static_cast<DWORD>(p.size()));
    if(!n||n>=p.size())throw Error("E_INTERNAL","Cannot resolve absolute executable path");
    p.resize(n);return std::filesystem::path(p).parent_path();
}
static std::string property(IPropertyStore*p,REFPROPERTYKEY key){
    PROPVARIANT v;PropVariantInit(&v);std::string s;
    HRESULT h=p->GetValue(key,&v);
    if(SUCCEEDED(h)){
        if(v.vt==VT_LPWSTR&&v.pwszVal)s=utf8(v.pwszVal);
        else if(v.vt==VT_CLSID&&v.puuid){wchar_t b[40]{};StringFromGUID2(*v.puuid,b,40);s=utf8(b);}
    }
    PropVariantClear(&v);return s;
}
std::vector<Device> enumerate(){
    ComPtr<IMMDeviceEnumerator> en;
    check(CoCreateInstance(__uuidof(MMDeviceEnumerator),nullptr,CLSCTX_INPROC_SERVER,__uuidof(IMMDeviceEnumerator),reinterpret_cast<void**>(en.put())),"Enumerate audio endpoints");
    std::vector<Device> result;
    for(auto flow:{eCapture,eRender}){
        ComPtr<IMMDeviceCollection> collection;
        check(en->EnumAudioEndpoints(flow,DEVICE_STATEMASK_ALL,collection.put()),"Enumerate audio endpoint states");
        UINT n=0;check(collection->GetCount(&n),"Read audio endpoint count");
        for(UINT i=0;i<n;++i){
            ComPtr<IMMDevice> dev;check(collection->Item(i,dev.put()),"Read audio endpoint");
            Device d;d.flow=flow==eCapture?"capture":"render";
            LPWSTR id=nullptr;check(dev->GetId(&id),"Read endpoint ID");
            try{d.id=utf8(id);}catch(...){CoTaskMemFree(id);throw;}CoTaskMemFree(id);
            DWORD state=0;check(dev->GetState(&state),"Read endpoint state");d.active=(state==DEVICE_STATE_ACTIVE);
            ComPtr<IPropertyStore> props;
            if(SUCCEEDED(dev->OpenPropertyStore(STGM_READ,props.put()))){
                d.name=property(props.get(),PKEY_Device_FriendlyName);
                d.interface_name=property(props.get(),PKEY_DeviceInterface_FriendlyName);
                const PROPERTYKEY container_key={DEVPKEY_Device_ContainerId.fmtid,DEVPKEY_Device_ContainerId.pid};
                d.container=property(props.get(),container_key);
            }
            // Activation/GetMixFormat does not Initialize/Start or capture audio.
            if(d.active){
                ComPtr<IAudioClient> client;
                HRESULT h=dev->Activate(__uuidof(IAudioClient),CLSCTX_INPROC_SERVER,nullptr,reinterpret_cast<void**>(client.put()));
                WAVEFORMATEX* mix=nullptr;
                if(SUCCEEDED(h)&&SUCCEEDED(client->GetMixFormat(&mix))){d.channels=mix->nChannels;d.mix_rate=mix->nSamplesPerSec;CoTaskMemFree(mix);}
            }
            if(d.name.empty())d.name="Unnamed audio endpoint";
            // Display text is bounded, but endpoint IDs are never truncated.
            auto display=wide(d.name);if(display.size()>128){display.resize(128);if(display.back()>=0xD800&&display.back()<=0xDBFF)display.pop_back();d.name=utf8(display);}
            // Disabled endpoints expose format through properties, not activation.
            if(!d.channels||!d.mix_rate){
                PROPVARIANT v;PropVariantInit(&v);
                if(props.get()&&SUCCEEDED(props->GetValue(PKEY_AudioEngine_DeviceFormat,&v))&&v.vt==VT_BLOB&&v.blob.cbSize>=sizeof(WAVEFORMATEX)){
                    auto* f=reinterpret_cast<const WAVEFORMATEX*>(v.blob.pBlobData);d.channels=f->nChannels;d.mix_rate=f->nSamplesPerSec;
                }
                PropVariantClear(&v);
            }
            // No fabricated format for inaccessible metadata; omit unusable entries.
            if(d.channels&&d.mix_rate&&!d.id.empty()&&unicode_length(d.id)<=4096)result.push_back(std::move(d));
        }
    }
    classify_devices(result);return result;
}
std::wstring user_mutex_name(){
    Handle token;HANDLE raw=nullptr;
    if(!OpenProcessToken(GetCurrentProcess(),TOKEN_QUERY,&raw))throw Error("E_INTERNAL","Cannot determine user SID");
    token.reset(raw);DWORD size=0;GetTokenInformation(token.get(),TokenUser,nullptr,0,&size);
    std::vector<unsigned char> data(size);
    if(!GetTokenInformation(token.get(),TokenUser,data.data(),size,&size))throw Error("E_INTERNAL","Cannot read user SID");
    LPWSTR sid=nullptr;
    if(!ConvertSidToStringSidW(reinterpret_cast<TOKEN_USER*>(data.data())->User.Sid,&sid))throw Error("E_INTERNAL","Cannot format user SID");
    std::wstring name=L"Global\\nvclean-audio-v1-";name+=sid;LocalFree(sid);return name;
}
ConfigFile::ConfigFile(std::filesystem::path isolated):path_(std::move(isolated)){
    if(!path_.empty())return;
    DWORD n=GetEnvironmentVariableW(L"LOCALAPPDATA",nullptr,0);
    if(!n)throw Error("E_CONFIG_WRITE_FAILED","LOCALAPPDATA is unavailable");
    std::wstring p(n,0);DWORD actual=GetEnvironmentVariableW(L"LOCALAPPDATA",p.data(),n);
    if(!actual||actual>=n)throw Error("E_CONFIG_WRITE_FAILED","LOCALAPPDATA changed");
    p.resize(actual);path_=std::filesystem::path(p)/L"nvclean"/L"config.json";
    if(!path_.is_absolute())throw Error("E_CONFIG_WRITE_FAILED","LOCALAPPDATA must be absolute");
}
Config ConfigFile::load(json&warnings){
    try{
        if(!std::filesystem::exists(path_))return {};
        if(std::filesystem::file_size(path_)>65536)throw Error("E_CONFIG_INVALID","Configuration exceeds 64 KiB");
        std::ifstream f(path_,std::ios::binary);if(!f)throw Error("E_CONFIG_INVALID","Cannot read configuration");
        return parse_config(std::string(std::istreambuf_iterator<char>(f),{}));
    }catch(...){invalid_=true;warnings.push_back({{"code","E_CONFIG_INVALID"},{"message","Invalid configuration preserved; not overwritten"}});return {};}
}
void ConfigFile::save(const Config&c,json&warnings){
    if(invalid_)return; // Invalid original is deliberately preserved for diagnosis.
    auto temp=path_;temp+=L"."+std::to_wstring(GetCurrentProcessId())+L".tmp";
    bool created=false;
    try{
        std::filesystem::create_directories(path_.parent_path());
        auto text=encode_config(c);
        Handle file(CreateFileW(temp.c_str(),GENERIC_WRITE,0,nullptr,CREATE_NEW,FILE_ATTRIBUTE_NORMAL,nullptr));
        if(file.get()==INVALID_HANDLE_VALUE)throw Error("E_CONFIG_WRITE_FAILED","Cannot create unique configuration temporary file");
        created=true;
        DWORD written=0;
        if(!WriteFile(file.get(),text.data(),static_cast<DWORD>(text.size()),&written,nullptr)||written!=text.size()||!FlushFileBuffers(file.get()))throw Error("E_CONFIG_WRITE_FAILED","Cannot flush configuration");
        file.reset();
        if(!MoveFileExW(temp.c_str(),path_.c_str(),MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH))throw Error("E_CONFIG_WRITE_FAILED","Cannot atomically replace configuration");
    }catch(...){
        // Delete only our exact temporary file; never the previous configuration.
        if(created)DeleteFileW(temp.c_str());
        bool found=false;for(auto&w:warnings)if(w.value("code","")=="E_CONFIG_WRITE_FAILED")found=true;
        if(!found)warnings.push_back({{"code","E_CONFIG_WRITE_FAILED"},{"message","Configuration was not saved"}});
    }
}
}
