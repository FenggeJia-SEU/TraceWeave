#pragma once
#include <chrono>
#include <cstdint>
#include <mutex>
#include <ostream>
#include <stdexcept>
#include <string>

namespace traceweave {
enum class Stage { send, receive, start, finish };

// Keep one writer per stream. The caller owns the stream and its flush policy.
class Writer {
    std::ostream& out_;
    std::mutex lock_;
    static std::string quoted(const std::string& value) {
        if (value.empty()) throw std::invalid_argument("empty identifier");
        std::string result = "\"";
        for (char c : value) {
            if (c == '"') result += '"';
            result += c;
        }
        return result + '"';
    }
    static const char* label(Stage s) {
        switch (s) {
            case Stage::send: return "send";
            case Stage::receive: return "receive";
            case Stage::start: return "start";
            case Stage::finish: return "finish";
        }
        throw std::invalid_argument("unknown stage");
    }
public:
    static std::int64_t now_us() {
        using namespace std::chrono;
        return duration_cast<microseconds>(system_clock::now().time_since_epoch()).count();
    }
    explicit Writer(std::ostream& out) : out_(out) {
        out_ << "session,source,target,seq,stage,time_us\n";
        if (!out_) throw std::runtime_error("cannot write header");
    }
    void event(const std::string& session, const std::string& source,
               const std::string& target, std::uint64_t seq, Stage stage,
               std::int64_t time_us = now_us()) {
        const auto row = quoted(session) + "," + quoted(source) + "," +
            quoted(target) + "," + std::to_string(seq) + "," + label(stage) +
            "," + std::to_string(time_us) + "\n";
        std::lock_guard<std::mutex> guard(lock_);
        out_ << row;
        if (!out_) throw std::runtime_error("cannot write event");
    }
};
} // namespace traceweave
