// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <nlohmann/json.hpp>
#include <array>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <vector>

namespace nv {
using json = nlohmann::json;
static_assert(NLOHMANN_JSON_VERSION_MAJOR == 3 && NLOHMANN_JSON_VERSION_MINOR == 11 &&
              NLOHMANN_JSON_VERSION_PATCH == 3, "Use nlohmann/json v3.11.3");
constexpr unsigned rate = 48000, frame = 480;
struct Error : std::runtime_error {
    std::string code; bool retryable; std::int64_t hr; bool has_hr;
    Error(std::string c, std::string m, bool r=false, std::int64_t h=0, bool present=false)
        : std::runtime_error(std::move(m)), code(std::move(c)), retryable(r), hr(h), has_hr(present) {}
    json value() const;
};
struct Request { std::int64_t id; std::string method; json params; };
json strict_json(const std::string& line);
std::size_t unicode_length(const std::string& text);
std::int64_t safe_id(const json& j);
Request parse_request(const std::string& line);
std::string response_line(std::int64_t id,const json&result,const json&snapshot);
struct State {
    std::uint64_t revision=0;
    std::string phase="idle";
    bool available=false, source_connected=false, output_connected=false;
    bool effect_requested=false;
    double intensity=0, last_positive=1;
    std::string mic_id, output_id;
    unsigned channels=1, dry_delay=0, capture_rate=0, render_rate=0;
    double queued_ms=0, ppm=0;
    std::uint64_t underruns=0, overruns=0, discontinuities=0;
    json error=nullptr, warnings=json::array();
    bool enabled() const {return available && effect_requested && intensity>0;}
    json value() const;
    void set_intensity(double x);
    void on();
    void off();
    void require_running() const;
};
struct Device {
    std::string id,name,flow,container,interface_name,blocked;
    bool active=false, cable=false;
    unsigned channels=0,mix_rate=0;
    json value() const;
};
void classify_devices(std::vector<Device>& devices);
void validate_pair(const std::vector<Device>& devices, const std::string& mic, const std::string& output);

// Fixed storage, no allocation. One producer and one consumer only.
template<class T, std::size_t N> class Spsc {
    std::array<T,N+1> data_{};
    alignas(64) std::atomic<std::size_t> read_{0};
    alignas(64) std::atomic<std::size_t> write_{0};
public:
    bool push(const T& x) {
        auto w=write_.load(std::memory_order_relaxed), next=(w+1)%(N+1);
        if(next==read_.load(std::memory_order_acquire)) return false;
        data_[w]=x; write_.store(next,std::memory_order_release); return true;
    }
    bool pop(T& x) {
        auto r=read_.load(std::memory_order_relaxed);
        if(r==write_.load(std::memory_order_acquire)) return false;
        x=data_[r]; read_.store((r+1)%(N+1),std::memory_order_release); return true;
    }
};
class Fifo {
    std::array<float,4800*2> data_{};
    unsigned read_=0,size_=0,channels_=1;
public:
    void reset(unsigned c) {channels_=c;read_=size_=0;data_.fill(0);}
    unsigned size() const {return size_;}
    unsigned space() const {return 4800-size_;}
    bool push(const float* x,unsigned n);
    unsigned pop(float* out,unsigned n);
};
struct ClockControl {
    double integral=0,ppm=0;
    double update(double queued_frames,double dt);
    void reset(){integral=ppm=0;}
};
struct Config {std::string mic_id,output_id;double last_positive=1;};
Config parse_config(const std::string& contents);
std::string encode_config(const Config& c);
}
