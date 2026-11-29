// SPDX-License-Identifier: AGPL-3.0-or-later
// What platform/window.cpp expects of the macOS application layer (macos_app.mm of OpenRAC, which this repository does not carry):
// nothing. The window opens without the menu bar's extras and the program shows under its file's name.

#if defined(__APPLE__)
namespace openrac::platform {

void macos_set_app_name(const char*) {}
void install_app_menus(bool) {}

}  // namespace openrac::platform
#endif
