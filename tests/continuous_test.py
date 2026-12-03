"""连续显示（按真实时间、sweep 之间留空）和 F9 写 cursor 的测试。
用法：QT_QPA_PLATFORM=offscreen python tests/continuous_test.py . <pyABF 的 data/abfs 目录> [截图.png]"""
import os, sys, numpy as np
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ["ABFVIEW_SETTINGS"] = "abfview-test"
sys.path.insert(0, sys.argv[1])
import abfview as av
from PySide6 import QtWidgets
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
A = sys.argv[2]  # pyABF 的 data/abfs 目录
fails = []
def check(c, msg):
    print(("ok  " if c else "FAIL"), msg)
    if not c: fails.append(msg)

# ABF1 synch array
d = av.AbfData(f"{A}/05210017_vc_abf1.abf")
print("abf1 times", d.sweep_times[:4], d.has_gaps)
check(np.allclose(np.diff(d.sweep_times), 60.0, atol=1e-3), "ABF1 synch start times = 60 s apart (header fEpisodeStartToStart)")
d.close()

w = av.MainWindow(); w.resize(1400, 800); w.show()
w.open_files([f"{A}/18711001.abf"]); app.processEvents()
v = w.view(); d = v.data
check(d.has_gaps and np.allclose(np.diff(d.sweep_times), 20.0, atol=1e-3), "18711001 sweeps 20 s apart, has gaps")
v.set_display_mode("continuous"); app.processEvents()
check(v.display_mode() == "continuous" and v._real_time(), "continuous mode on")
lo, hi = v._x_extent()
check(abs(hi - (29 * 20 + 1.5)) < 1e-3, f"extent {hi:.3f} == 581.5")
v.fit_x(); v._redraw_curves()
x, y = v.curves[0].getData()
check(np.isnan(y).sum() >= 29, f"curve has NaN gaps ({np.isnan(y).sum()})")
check(np.nanmax(x) <= hi + 1e-6 and np.nanmin(x) >= -1e-6, "curve x within extent")
# mapping
for t in (0.0, 0.7, 20.5, 41.49, 300.2):
    i = v._t2i(t)
    t2 = float(v._i2t(i))
    check(abs(t2 - t) < 1.0 / d.fs + 1e-9, f"roundtrip t={t} -> i={i} -> {t2:.6f}")
i_gap = v._t2i(10.0)  # in gap after sweep 0
check(i_gap == d.sweep_starts[0] + d.sweep_lens[0] - 1, "gap maps to last sample of previous sweep")
# cursor readout
v._set_cursor(1, 20.5); v._set_cursor(2, 40.25)
i1 = v._index_at(20.5)
check(i1 == d.sweep_starts[1] + int(round(0.5 * d.fs)), "cursor 1 index in sweep 2")
check(abs(d.value(0, i1) - float(d.scale(0, d.raw[i1:i1+1, 0])[0])) < 1e-3 * max(1, abs(d.value(0, i1))), "cursor value")
rows = v.cursor_rows()
check(rows and rows[0][4] == 20.5, f"cursor rows t1 {rows[0][4] if rows else None}")
v.write_cursors(True); v.write_cursors(True); v.write_cursors(False)
t = w.results.sheets["Cursors"][0]
check(t.rowCount() == 2 * len(rows), f"append twice + write once -> {t.rowCount()} rows")
# stats across gap: cursors 1-2 from 20.5 to 40.25
st = v.compute_statistics(region=0, base=0, pol="pos")
check(len(st) == 1 and abs(st[0][4] - 20.5) < 1e-3 and abs(st[0][5] - 40.25) < 1e-3, f"stats region {st[0][4:6] if st else None}")
pk_t = st[0][8]
check(20.5 <= pk_t <= 21.5 or 40.0 <= pk_t <= 40.25 + 1e-6, f"peak time {pk_t} lies on data, not in gap")
# events: run on whole file
rows_ev, summ = v.compute_events(threshold=float(np.nanmax(y)) * 0.5, baseline=0.0, direction=1, min_gap=0.001, region=0, sweeps=0) if hasattr(v, "compute_events") else (None, None)
if rows_ev:
    ts = np.array([r[5] for r in rows_ev])
    inside = [any(d.sweep_times[k] - 1e-6 <= tt <= d.sweep_times[k] + d.sweep_lens[k] / d.fs + 1e-6 for k in range(d.sweep_count)) for tt in ts]
    check(all(inside), f"{len(ts)} events all inside sweeps")
# switch to concat keeps cursor on same sample
v.set_display_mode("concat"); app.processEvents()
check(v.display_mode() == "concat" and not v._real_time(), "concat mode")
check(v._index_at(v.cursor_pos[1]) == i1, f"cursor 1 kept on same sample after switch ({v.cursor_pos[1]:.4f})")
check(abs(v._x_extent()[1] - d.npts / d.fs) < 1e-6, "concat extent = npts/fs")
v.set_display_mode("continuous")
check(v._index_at(v.cursor_pos[1]) == i1, "cursor 1 back on same sample")
# set_sweep jumps to real time
v.set_sweep(5); xr = v.plots[0].vb.viewRange()[0]
check(abs(xr[0] - 100.0) < 1e-3, f"set_sweep(5) view starts at {xr[0]:.3f}")
v.set_display_mode("sweeps")
check(not v.continuous, "back to sweeps")
v.set_display_mode("continuous")
# sample-step arrow across gap
v._set_active_cursor(1); v._set_cursor(1, float(v._i2t(d.sweep_starts[2] - 1)))
v.arrow(+1, "sample")
check(v._index_at(v.cursor_pos[1]) == d.sweep_starts[2], f"⌘→ from last sample of sweep 2 jumps to first of sweep 3 (x={v.cursor_pos[1]:.4f})")
if len(sys.argv) > 3:
    w.grab().save(sys.argv[3])

# tag files: tags still land in right sweep
w.open_files([f"{A}/16d05007_vc_tags.abf"]); app.processEvents()
v = w.view(); d = v.data; a = d.abf
check(all(sw == int(np.floor(ts)) for (sw, _), ts in zip(d.tag_pos, a.tagSweeps)), "no-gap file: tag sweeps same as pyabf")
v.set_display_mode("continuous")
check(not d.has_gaps and not v._real_time(), "no-gap file uses concat path")
print("FAILS:", len(fails))
sys.exit(1 if fails else 0)
