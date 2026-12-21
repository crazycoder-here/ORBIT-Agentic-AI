import sys
import webview
def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9393
    url = f"http://127.0.0.1:{port}/"
    window = webview.create_window(
        title="ORBIT :: PROJECT SCHEMATIC",
        url=url,
        width=1100,
        height=800,
        resizable=True,
        frameless=True,
        transparent=False,
        on_top=True,
        background_color="#000608",
        text_select=False,
        min_size=(700, 550),
    )
    webview.start(debug=False, http_server=False, gui="edgechromium")
if __name__ == "__main__":
    main()
