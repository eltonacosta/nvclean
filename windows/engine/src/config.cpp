// SPDX-License-Identifier: GPL-3.0-or-later
#include "core.hpp"
namespace nv {
Config parse_config(const std::string&s){
    try {
        json j;
        try{j=strict_json(s);}catch(const Error&){throw Error("E_CONFIG_INVALID","Invalid configuration JSON");}
        if(!j.is_object()||j.size()!=4||!j.contains("schema_version")||j["schema_version"]!=1||!j["schema_version"].is_number_integer()||
           !j.contains("mic_id")||!j.contains("output_id")||!j.contains("last_positive_intensity"))throw Error("E_CONFIG_INVALID","Invalid configuration schema");
        Config c;
        for(auto k:{"mic_id","output_id"})if(!j[k].is_null()&&(!j[k].is_string()||j[k].get<std::string>().empty()||unicode_length(j[k].get<std::string>())>4096||j[k].get<std::string>().find('\0')!=std::string::npos))throw Error("E_CONFIG_INVALID","Invalid configured ID");
        c.mic_id=j["mic_id"].is_null()?"":j["mic_id"].get<std::string>();c.output_id=j["output_id"].is_null()?"":j["output_id"].get<std::string>();
        if(!j["last_positive_intensity"].is_number())throw Error("E_CONFIG_INVALID","Invalid saved intensity");
        c.last_positive=j["last_positive_intensity"].get<double>();
        if(!std::isfinite(c.last_positive)||c.last_positive<=0||c.last_positive>1)throw Error("E_CONFIG_INVALID","Invalid saved intensity");
        return c;
    }catch(const json::exception&){throw Error("E_CONFIG_INVALID","Invalid configuration JSON/UTF-8");}
}
std::string encode_config(const Config&c){return json{{"schema_version",1},{"mic_id",c.mic_id.empty()?json(nullptr):json(c.mic_id)},{"output_id",c.output_id.empty()?json(nullptr):json(c.output_id)},{"last_positive_intensity",c.last_positive}}.dump(2);}
}
