#include "../include/traceweave.hpp"
#include <iostream>

int main() {
    traceweave::Writer log(std::cout);
    using traceweave::Stage;
    // Explicit timestamps make this fixture reproducible. Omit for system time.
    log.event("lab", "host", "node,\"B\"", 7, Stage::send, 1000);
    log.event("lab", "host", "node,\"B\"", 7, Stage::receive, 1400);
    log.event("lab", "host", "node,\"B\"", 7, Stage::start, 1450);
    log.event("lab", "host", "node,\"B\"", 7, Stage::finish, 2000);
}
