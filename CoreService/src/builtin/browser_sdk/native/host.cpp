#include <WebView2.h>
#include <WebView2EnvironmentOptions.h>
#include <iostream>
#include <memory>
#include <string>
#include <thread>
#include <vector>
#include <windows.h>
#include <wrl.h>

// This host is a private page-scoped CDP endpoint, never a desktop browser service.

using Microsoft::WRL::Callback;
using Microsoft::WRL::ComPtr;
ComPtr<ICoreWebView2Environment> environment;
ComPtr<ICoreWebView2Controller> controller;
ComPtr<ICoreWebView2> view;
ComPtr<ICoreWebView2_11> sessions;
HWND window;
std::vector<ComPtr<ICoreWebView2DevToolsProtocolEventReceiver>> receivers;

std::wstring wide(const std::string &value)
{
    int n = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, value.data(), (int)value.size(),
                                nullptr, 0);
    std::wstring result(n, 0);
    MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, value.data(), (int)value.size(),
                        result.data(), n);
    return result;
}
std::string utf8(const wchar_t *value)
{
    if (!value)
        return "";
    int n = WideCharToMultiByte(CP_UTF8, 0, value, -1, nullptr, 0, nullptr, nullptr);
    std::string result(n, 0);
    WideCharToMultiByte(CP_UTF8, 0, value, -1, result.data(), n, nullptr, nullptr);
    result.pop_back();
    return result;
}
std::vector<std::string> split(const std::string &line)
{
    std::vector<std::string> result;
    size_t start = 0;
    for (int i = 0; i < 4; i++)
    {
        auto end = line.find('\t', start);
        if (end == std::string::npos)
            break;
        result.push_back(line.substr(start, end - start));
        start = end + 1;
    }
    result.push_back(line.substr(start));
    return result;
}
void emit(const std::string &line)
{
    std::cout << line << std::endl;
}
std::string processes()
{
    ComPtr<ICoreWebView2Environment8> api;
    ComPtr<ICoreWebView2ProcessInfoCollection> collection;
    if (FAILED(environment.As(&api)) || FAILED(api->GetProcessInfos(&collection)))
        return "null";
    UINT count = 0;
    collection->get_Count(&count);
    std::string value = "[";
    for (UINT i = 0; i < count; ++i)
    {
        ComPtr<ICoreWebView2ProcessInfo> info;
        INT32 pid = 0;
        COREWEBVIEW2_PROCESS_KIND kind{};
        if (FAILED(collection->GetValueAtIndex(i, &info)) || FAILED(info->get_ProcessId(&pid)) ||
            FAILED(info->get_Kind(&kind)))
            return "null";
        value += (i ? "," : "") + std::string("{\"pid\":") + std::to_string(pid) +
                 ",\"kind\":" + std::to_string((int)kind) + "}";
    }
    return value + "]";
}
void event(const std::string &name)
{
    ComPtr<ICoreWebView2DevToolsProtocolEventReceiver> receiver;
    HRESULT hr = view->GetDevToolsProtocolEventReceiver(wide(name).c_str(), &receiver);
    if (FAILED(hr))
    {
        emit("F\tevent\t" + name);
        return;
    }
    EventRegistrationToken token{};
    receiver->add_DevToolsProtocolEventReceived(
        Callback<ICoreWebView2DevToolsProtocolEventReceivedEventHandler>(
            [name](ICoreWebView2 *,
                   ICoreWebView2DevToolsProtocolEventReceivedEventArgs *args) -> HRESULT {
                LPWSTR json = nullptr, session = nullptr;
                args->get_ParameterObjectAsJson(&json);
                ComPtr<ICoreWebView2DevToolsProtocolEventReceivedEventArgs2> extra;
                if (SUCCEEDED(args->QueryInterface(IID_PPV_ARGS(&extra))))
                    extra->get_SessionId(&session);
                emit("E\t" + name + "\t" + utf8(session) + "\t" + utf8(json));
                CoTaskMemFree(json);
                CoTaskMemFree(session);
                return S_OK;
            })
            .Get(),
        &token);
    receivers.push_back(receiver);
}
void command(const std::string &line)
{
    if (line == "P")
    {
        emit("P\t" + processes());
        return;
    }
    auto parts = split(line);
    if (parts.size() == 2 && parts[0] == "E")
    {
        event(parts[1]);
        return;
    }
    if (parts.size() == 5 && parts[0] == "C")
    {
        std::string id = parts[1];
        auto callback = Callback<ICoreWebView2CallDevToolsProtocolMethodCompletedHandler>(
            [id](HRESULT hr, LPCWSTR json) -> HRESULT {
                emit("R\t" + id + "\t" + std::to_string((long)hr) + "\t" + utf8(json));
                return S_OK;
            });
        HRESULT hr = sessions->CallDevToolsProtocolMethodForSession(
            wide(parts[2]).c_str(), wide(parts[3]).c_str(), wide(parts[4]).c_str(), callback.Get());
        if (FAILED(hr))
            emit("R\t" + id + "\t" + std::to_string((long)hr) + "\t{}");
    }
}
LRESULT CALLBACK dispatch(HWND hwnd, UINT message, WPARAM wparam, LPARAM lparam)
{
    if (message == WM_APP + 1)
    {
        auto line = reinterpret_cast<std::string *>(lparam);
        command(*line);
        delete line;
        return 0;
    }
    if (message == WM_APP + 2)
    {
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(hwnd, message, wparam, lparam);
}
int wmain(int argc, wchar_t **argv)
{
    if (argc != 4 || FAILED(CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED)))
        return 2;
    HANDLE token = nullptr;
    BOOL container = FALSE, job = FALSE;
    DWORD size = 0;
    if (!OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &token))
        return 8;
    BOOL queried =
        GetTokenInformation(token, TokenIsAppContainer, &container, sizeof(container), &size);
    CloseHandle(token);
    IsProcessInJob(GetCurrentProcess(), nullptr, &job);
    if (!queried || !container || !job)
    {
        emit("F\tisolation\tAppContainer and an owning Job are required");
        return 8;
    }
    WNDCLASSW wc{};
    wc.lpfnWndProc = dispatch;
    wc.hInstance = GetModuleHandleW(nullptr);
    wc.lpszClassName = L"ZeekPrivateBrowser";
    if (!RegisterClassW(&wc))
        return 3;
    window = CreateWindowW(wc.lpszClassName, L"Zeek Private Browser", WS_OVERLAPPEDWINDOW, 0, 0,
                           1000, 800, nullptr, nullptr, wc.hInstance, nullptr);
    if (!window)
        return 4;
    auto options = Microsoft::WRL::Make<CoreWebView2EnvironmentOptions>();
    HRESULT hr = CreateCoreWebView2EnvironmentWithOptions(
        argv[1], argv[2], options.Get(),
        Callback<ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler>(
            [argv](HRESULT result, ICoreWebView2Environment *env) -> HRESULT {
                if (FAILED(result))
                {
                    emit("F\tenvironment\t" + std::to_string((long)result));
                    PostQuitMessage(5);
                    return S_OK;
                }
                environment = env;
                return env->CreateCoreWebView2Controller(
                    window,
                    Callback<ICoreWebView2CreateCoreWebView2ControllerCompletedHandler>(
                        [argv](HRESULT status, ICoreWebView2Controller *ctrl) -> HRESULT {
                            if (FAILED(status))
                            {
                                emit("F\tcontroller\t" + std::to_string((long)status));
                                PostQuitMessage(6);
                                return S_OK;
                            }
                            controller = ctrl;
                            if (FAILED(ctrl->get_CoreWebView2(&view)) || FAILED(view.As(&sessions)))
                            {
                                emit("F\tinterfaces\tUnsupported WebView2 Runtime");
                                PostQuitMessage(6);
                                return S_OK;
                            }
                            RECT bounds{0, 0, 1000, 800};
                            ctrl->put_Bounds(bounds);
                            ctrl->put_IsVisible(TRUE);
                            ComPtr<ICoreWebView2Settings> settings;
                            view->get_Settings(&settings);
                            settings->put_AreHostObjectsAllowed(FALSE);
                            settings->put_IsWebMessageEnabled(FALSE);
                            settings->put_AreDefaultScriptDialogsEnabled(FALSE);
                            settings->put_AreDefaultContextMenusEnabled(FALSE);
                            settings->put_AreDevToolsEnabled(FALSE);
                            settings->put_IsStatusBarEnabled(FALSE);
                            EventRegistrationToken permission{}, popup{};
                            view->add_PermissionRequested(
                                Callback<ICoreWebView2PermissionRequestedEventHandler>(
                                    [](ICoreWebView2 *,
                                       ICoreWebView2PermissionRequestedEventArgs *args) -> HRESULT {
                                        return args->put_State(COREWEBVIEW2_PERMISSION_STATE_DENY);
                                    })
                                    .Get(),
                                &permission);
                            view->add_NewWindowRequested(
                                Callback<ICoreWebView2NewWindowRequestedEventHandler>(
                                    [](ICoreWebView2 *,
                                       ICoreWebView2NewWindowRequestedEventArgs *args) -> HRESULT {
                                        return args->put_Handled(TRUE);
                                    })
                                    .Get(),
                                &popup);
                            ComPtr<ICoreWebView2_4> downloads;
                            EventRegistrationToken download{}, navigation{};
                            if (FAILED(view.As(&downloads)))
                            {
                                emit("F\tdownloads\tDownload isolation is unavailable");
                                PostQuitMessage(6);
                                return S_OK;
                            }
                            downloads->add_DownloadStarting(
                                Callback<ICoreWebView2DownloadStartingEventHandler>(
                                    [](ICoreWebView2 *,
                                       ICoreWebView2DownloadStartingEventArgs *args) -> HRESULT {
                                        return args->put_Cancel(TRUE);
                                    })
                                    .Get(),
                                &download);
                            auto navigationHandler =
                                Callback<ICoreWebView2NavigationStartingEventHandler>(
                                    [](ICoreWebView2 *,
                                       ICoreWebView2NavigationStartingEventArgs *args) -> HRESULT {
                                        LPWSTR uri = nullptr;
                                        args->get_Uri(&uri);
                                        std::wstring value = uri ? uri : L"";
                                        CoTaskMemFree(uri);
                                        if (value.rfind(L"https://preview.zeek.invalid/", 0) != 0)
                                            args->put_Cancel(TRUE);
                                        return S_OK;
                                    });
                            view->add_NavigationStarting(navigationHandler.Get(), &navigation);
                            view->add_FrameNavigationStarting(navigationHandler.Get(), &navigation);
                            ComPtr<ICoreWebView2_3> mapping;
                            view.As(&mapping);
                            if (!mapping || FAILED(mapping->SetVirtualHostNameToFolderMapping(
                                                L"preview.zeek.invalid", argv[3],
                                                COREWEBVIEW2_HOST_RESOURCE_ACCESS_KIND_DENY_CORS)))
                            {
                                emit("F\tmapping\tSnapshot mapping failed");
                                PostQuitMessage(6);
                                return S_OK;
                            }
                            emit("S\tready");
                            std::thread([] {
                                std::string line;
                                char ch;
                                while (std::cin.get(ch))
                                {
                                    if (ch == '\n')
                                    {
                                        auto request =
                                            std::make_unique<std::string>(std::move(line));
                                        line.clear();
                                        if (!PostMessageW(window, WM_APP + 1, 0,
                                                          reinterpret_cast<LPARAM>(request.get())))
                                            break;
                                        request.release();
                                    }
                                    else
                                    {
                                        line += ch;
                                        if (line.size() > 32 * 1024 * 1024)
                                            break;
                                    }
                                }
                                PostMessageW(window, WM_APP + 2, 0, 0);
                            }).detach();
                            return S_OK;
                        })
                        .Get());
            })
            .Get());
    if (FAILED(hr))
    {
        emit("F\tcreate\t" + std::to_string((long)hr));
        return 7;
    }
    MSG message;
    while (GetMessageW(&message, nullptr, 0, 0) > 0)
    {
        TranslateMessage(&message);
        DispatchMessageW(&message);
    }
    if (controller)
        controller->Close();
    sessions.Reset();
    view.Reset();
    controller.Reset();
    environment.Reset();
    CoUninitialize();
    return (int)message.wParam;
}
