import sys
import webview
WINDOW_TITLE = "ORBIT :: PROJECT EDITH (3D NEURAL REASONING CORE)"
def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9494
    url = f"http://127.0.0.1:{port}/"
    try:
        window = webview.create_window(
            title=WINDOW_TITLE,
            url=url,
            width=1280,
            height=860,
            resizable=True,
            frameless=True,
            transparent=False,
            on_top=True,
            background_color="#000608",
            text_select=False,
            min_size=(800, 600),
            easy_drag=False,
        )
        webview.start(debug=False, http_server=False, gui="edgechromium")
    except Exception as e:
        import traceback
        with open("edith_viewer.log", "w", encoding="utf-8") as f:
            f.write(f"Viewer Error: {e}\n{traceback.format_exc()}\n")
        raise e
if __name__ == "__main__":
    main()
