// blood-search-office FILE...: prints "ENCRYPTED READABLE [LABEL_ID...]" per file, in argument order.
// Only the index command runs it, so normal searches never load libgsf.
#include "core.hpp"

#include <iostream>

int main(int argc, char** argv) {
    for (int i = 1; i < argc; ++i) {
        auto labels = blood::read_office_labels(argv[i]);
        std::cout << labels.encrypted << ' ' << labels.readable;
        for (const auto& id : labels.ids) std::cout << ' ' << id;
        std::cout << '\n';
    }
    return std::cout.good() ? 0 : 2;
}
