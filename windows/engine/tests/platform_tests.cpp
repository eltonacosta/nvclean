// SPDX-License-Identifier: GPL-3.0-or-later
#include "windows.hpp"
#include <fstream>
#include <iostream>
int main(){
    using namespace nv;
    auto root=std::filesystem::temp_directory_path()/("nvclean-platform-test-"+std::to_string(GetCurrentProcessId()));
    try{
        if(sha256("abc",3)!="ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")throw std::runtime_error("SHA256 known vector");
        std::filesystem::create_directory(root);
        auto path=root/"config.json";
        ConfigFile file(path);json warnings=json::array();
        auto empty=file.load(warnings);
        if(!empty.mic_id.empty()||!warnings.empty())throw std::runtime_error("missing config defaults");
        file.save({"fixture-mic","fixture-cable",.6},warnings);
        if(!warnings.empty()||file.load(warnings).last_positive!=.6)throw std::runtime_error("atomic config roundtrip");
        file.save({"fixture-mic-2","fixture-cable-2",.8},warnings);
        if(!warnings.empty()||file.load(warnings).last_positive!=.8)throw std::runtime_error("atomic config replacement");
        {std::ofstream f(path,std::ios::binary|std::ios::trunc);f<<"invalid fixture (preserve)";}
        ConfigFile invalid(path);warnings=json::array();invalid.load(warnings);invalid.save({"new","new",1},warnings);
        std::ifstream f(path,std::ios::binary);std::string original((std::istreambuf_iterator<char>(f)),{});f.close();
        if(original!="invalid fixture (preserve)"||warnings.size()!=1||warnings[0]["code"]!="E_CONFIG_INVALID")throw std::runtime_error("invalid config preservation");
        {std::ofstream deny(root/"not-a-directory");deny<<"fixture";}
        ConfigFile unwritable(root/"not-a-directory"/"config.json");warnings=json::array();unwritable.save({"m","o",1},warnings);
        if(warnings.empty()||warnings[0]["code"]!="E_CONFIG_WRITE_FAILED")throw std::runtime_error("write failure warning");
        // These are our exact synthetic fixtures, not user config files.
        std::filesystem::remove(path);std::filesystem::remove(root/"not-a-directory");std::filesystem::remove(root);
        std::cout<<"Windows isolated persistence checks passed; no audio opened\n";return 0;
    }catch(const std::exception&e){std::cerr<<e.what()<<"; fixture retained at "<<root<<'\n';return 1;}
}
