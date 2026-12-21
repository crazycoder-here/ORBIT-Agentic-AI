import argparse, subprocess, time, statistics

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()
    if args.dry:
        print("DRY RUN: plan only")
        return
    import window_snapper as ws
    print("=== SNAP BATTERY START ===")
    # open targets
    procs = []
    try:
        procs.append(subprocess.Popen(["notepad.exe"]))
        procs.append(subprocess.Popen(["notepad.exe"]))
        procs.append(subprocess.Popen(["explorer.exe"]))
        time.sleep(2)
    except Exception as e:
        print("launch err", e)
    wins = ws.list_open_windows()
    print("Open windows:", len(wins))
    # timing
    times = []
    for _ in range(10):
        t0 = time.perf_counter()
        ws.snap_window("notepad", "left_half")
        times.append((time.perf_counter()-t0)*1000)
    print("median snap ms:", statistics.median(times))
    # cleanup
    for p in procs:
        try: p.terminate()
        except: pass
    print("=== SNAP BATTERY END ===")
    with open("SNAP_BATTERY_RESULTS.txt", "w") as f:
        f.write("done\n")

if __name__ == "__main__":
    main()
