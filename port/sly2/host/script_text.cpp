// SPDX-License-Identifier: AGPL-3.0-or-later
// Prints Splice expressions: see script_text.h.

#include "script_text.h"

#include "cref.h"
#include "eopid.h"
#include "splicetokens.h"
#include "splopt.h"
#include "timedcall.h"

#include <dlfcn.h>

#include <cstdio>
#include <cstdlib>
#include <map>
#include <vector>

extern "C" void *g_arefopEntry[];
extern ARYSPLOPT RO_00279AD0[];

namespace sly2::host {

namespace {

constexpr int kClassCount = 199;
constexpr int kWordsOfBuiltin = 3;  // the function, how many arguments it needs, whether it takes more
constexpr size_t kLineWidth = 120;

std::string name_of(const void *function) {
    Dl_info symbol{};
    if (function == nullptr || dladdr(function, &symbol) == 0 || symbol.dli_sname == nullptr) return "";
    return symbol.dli_sname;
}

// The function an option reaches, in the first class that has it: a number means the same option in every class.
std::string name_of_option(unsigned option) {
    static std::map<unsigned, std::string> names;
    if (names.empty()) {
        for (int index = 0; index < kClassCount; ++index) {
            const ARYSPLOPT &options = RO_00279AD0[index];
            for (int place = 0; place < options.csplopt; ++place) {
                const EOPID *record = static_cast<const EOPID *>(options.asplopt[place].peopid);
                if (record == nullptr) continue;
                std::string name;
                if ((record->grfeopid & 1) != 0) name = name_of(reinterpret_cast<const void *>(record->set.pfnMethod));
                else if ((record->grfeopid & 0x10) == 0 && record->set.pmfSet.index == -1)
                    name = name_of(reinterpret_cast<const void *>(record->set.pmfSet.pfn_or_delta2.pfn));
                std::string &known = names[options.asplopt[place].optid];
                if (known.empty()) known = name;
            }
        }
    }
    const auto found = names.find(option);
    return found == names.end() ? "" : found->second;
}

std::string text_of_value(const CRef &value, int depth) {
    static const char *const tokens[] = {"()",   "set",  "define", "token3", "token4", "assert", "operand", "if",     "or",    "and",   "cond",
                                         "else", "case", "let",    "while",  "lambda", "begin",  "nil",     "quote", "token19", "rest"};
    char text[96];
    switch (static_cast<int>(value.m_tagk)) {
        case TAGK_S32: return std::to_string(value.m_tag.m_n);
        case TAGK_F32: std::snprintf(text, sizeof text, "%g", value.m_tag.m_g); return text + std::string("f");
        case TAGK_Bool: return value.m_tag.m_bool != 0 ? "true" : "false";
        case TAGK_Symid: {
            const std::string name = name_of_option(value.m_tag.m_symid);
            return "$" + std::to_string(value.m_tag.m_symid) + (name.empty() ? "" : ":" + name);
        }
        case TAGK_Bifk: return name_of(g_arefopEntry[value.m_tag.m_bifk * kWordsOfBuiltin]);
        case TAGK_Pair: return script_text(value.m_tag.m_ppair, depth + 1);
        case TAGK_Nil: return "none";
        default: break;
    }
    if (value.m_tagk >= 0 && value.m_tagk < static_cast<int>(sizeof tokens / sizeof *tokens)) return tokens[value.m_tagk];
    std::snprintf(text, sizeof text, "kind%d", static_cast<int>(value.m_tagk));
    return text;
}

bool tracing() {
    static const bool wanted = std::getenv("SLY2_TRACE_SCRIPTS") != nullptr;
    return wanted;
}

}  // namespace

std::string script_text(const CPair *pair, int depth) {
    std::vector<std::string> parts;
    size_t width = 0;
    for (; pair != nullptr; pair = pair->next) {
        parts.push_back(text_of_value(pair->ref, depth));
        width += parts.back().size() + 1;
        if (parts.back().find('\n') != std::string::npos) width = kLineWidth + 1;
    }
    const std::string separator = width > kLineWidth ? "\n" + std::string(2 * (depth + 1), ' ') : " ";
    std::string text = "(";
    for (size_t index = 0; index < parts.size(); ++index) text += (index != 0 ? separator : "") + parts[index];
    return text + ")";
}

}  // namespace sly2::host

extern "C" void sly2_host_trace_script(int block, int entry, const CPair *pair) {
    if (!sly2::host::tracing() || pair == nullptr) return;
    std::fprintf(stderr, "script: block %d entry %d\n%s\n", block, entry, sly2::host::script_text(pair).c_str());
}

extern "C" void sly2_host_trace_script_owner(int block, int entry, int object, int object_class) {
    if (!sly2::host::tracing() || entry == -1) return;
    std::fprintf(stderr, "script: object %d of class %d runs block %d entry %d\n", object, object_class, block, entry);
}
