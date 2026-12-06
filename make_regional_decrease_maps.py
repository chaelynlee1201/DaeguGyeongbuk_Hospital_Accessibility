"""
Figure 2: 지역별 상대 감소율 '중앙값' 단계구분도 (시간대별 별도, 등간격).

- 각 1km 격자를 '교차 면적이 가장 큰' 시군구에 배정(경계 격자 처리).
- 시군구별 상대 감소율(dec_pct) 중앙값을 산정.
- 메인 지도: 경북 8개 시·군 + 대구광역시(자치구 통합) = 9개 지역.
- 삽도(inset): 대구광역시만 확대, 자치구(중·동·서·남·북·수성·달서구, 달성·군위군) 단위.
- 시간대별 3종 생성:
    (A) regional_decrease_<period>.png          : 메인 + 옆 삽도
    (B) regional_decrease_<period>_noinset.png  : 삽도 없이 메인만 (PPT용)
    (C) regional_decrease_<period>_overlay.png  : 삽도를 대구 위치에 겹쳐 배치

입력:
  data/g2sfca_timeseries/g2sfca_ts_grid_percentiles_{0900,1200}.gpkg  (GRID_CD, dec_pct)
  data/grid_1km_population_daegugyeongbuk/...shp  (격자 폴리곤, GRID_CD)
  data/BND_SIGUNGU_PG/...shp

실행(서버):
  conda activate GTFS
  python make_regional_decrease_maps.py
"""
import os
import numpy as np
import geopandas as gpd
import pandas as pd

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patheffects as pe
from matplotlib.patches import Rectangle

GRID_SHP = "data/grid_1km_population_daegugyeongbuk/grid_1km_population_daegugyeongbuk.shp"
SIGUNGU_SHP = "data/BND_SIGUNGU_PG/BND_SIGUNGU_PG.shp"
# 임계 d0(분): 환경변수 D0_MIN로 선택(기본 60). 60이면 기존 경로 유지.
D0_MIN = int(os.environ.get("D0_MIN", "60"))
_TS_DIR = "data/g2sfca_timeseries" if D0_MIN == 60 else f"data/g2sfca_timeseries_{D0_MIN}min"
PCT_GPKG = f"{_TS_DIR}/g2sfca_ts_grid_percentiles_{{period}}.gpkg"
OUT_DIR = "data/regional_maps" if D0_MIN == 60 else f"data/regional_maps_{D0_MIN}min"
PERIODS = {"0900": "09:00 출발", "1200": "12:00 출발"}

DAEGU_CODES = ["22010", "22020", "22030", "22040", "22050", "22060", "22070", "22510", "22520"]
GYEONGBUK_CODES = ["37030", "37050", "37070", "37100", "37560", "37570", "37580", "37590"]
TARGET_CODES = DAEGU_CODES + GYEONGBUK_CODES
N_CLASSES = 5
CMAP = "OrRd"

EXCL_GRAY = "#bdbdbd"   # 산정 제외(값 없음) 표시 회색
os.makedirs(OUT_DIR, exist_ok=True)


def classed_legend_handles(bounds, cmap, n, excluded_label="산정 제외", include_excluded=True):
    """등간격 구간 직사각형 범례 핸들(높은 구간→낮은 구간 → 회색 제외). 분위 지도와 동일 구조."""
    from matplotlib.patches import Patch
    b = np.asarray(bounds, dtype=float)
    handles = []
    for i in range(n - 1, -1, -1):
        handles.append(Patch(facecolor=cmap(i), edgecolor="none",
                             label=f"{b[i]:.0f}–{b[i+1]:.0f}"))
    if include_excluded:
        handles.append(Patch(facecolor=EXCL_GRAY, edgecolor="none", label=excluded_label))
    return handles


def label_point(geom):
    """라벨 위치: 멀티폴리곤이면 '가장 큰 조각'의 대표점(엉뚱한 작은 섬 방지)."""
    g = geom
    if g.geom_type == "MultiPolygon":
        g = max(g.geoms, key=lambda p: p.area)
    return g.representative_point()


def _nice_len(width_m):
    """축척 막대 길이: 지도 폭의 약 28% 이하에서 가장 큰 '깔끔한' 거리(m)."""
    target = width_m * 0.28
    cands = [5000, 10000, 20000, 25000, 50000, 100000]
    ok = [c for c in cands if c <= target]
    return ok[-1] if ok else cands[0]


def add_north_arrow(ax, loc=(0.93, 0.86)):
    """방위표(N, 북쪽 위) — 축(ax)당 1개."""
    x, y = loc
    ax.annotate("", xy=(x, y + 0.10), xytext=(x, y), xycoords="axes fraction",
                arrowprops=dict(arrowstyle="-|>", color="#1a1a1a", lw=2), zorder=6)
    ax.text(x, y + 0.115, "N", transform=ax.transAxes, ha="center", va="bottom",
            fontsize=11, fontweight="bold", zorder=6,
            path_effects=[pe.withStroke(linewidth=2, foreground="white")])


def add_scale_bar(ax, loc=(0.06, 0.05)):
    """축척 막대 — 축(ax)당 1개. 좌표계는 미터(EPSG:5179)."""
    x0, x1 = ax.get_xlim(); y0, y1 = ax.get_ylim()
    L = _nice_len(x1 - x0)
    bx = x0 + (x1 - x0) * loc[0]; by = y0 + (y1 - y0) * loc[1]
    ax.plot([bx, bx + L], [by, by], color="#1a1a1a", lw=3, solid_capstyle="butt", zorder=6)
    ax.text(bx + L / 2, by + (y1 - y0) * 0.015, f"{int(L / 1000)} km",
            ha="center", va="bottom", fontsize=9, fontweight="bold", zorder=6,
            path_effects=[pe.withStroke(linewidth=2, foreground="white")])
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1)


def set_korean_font():
    from matplotlib import font_manager as fm
    for name in ["NanumGothic", "Noto Sans CJK KR", "Noto Sans KR", "Malgun Gothic",
                 "AppleGothic", "UnDotum", "NanumBarunGothic"]:
        if name in {f.name for f in fm.fontManager.ttflist}:
            plt.rcParams["font.family"] = name
            break
    else:
        print("[경고] 한글 폰트 없음")
    plt.rcParams["axes.unicode_minus"] = False


def assign_grid_to_sigungu(grid, sig):
    """각 격자를 교차 면적이 최대인 시군구(SIGUNGU_CD)에 배정 → GRID_CD별 코드 매핑."""
    ov = gpd.overlay(grid[["GRID_CD", "geometry"]], sig[["SIGUNGU_CD", "geometry"]],
                     how="intersection", keep_geom_type=True)
    ov["a"] = ov.geometry.area
    idx = ov.groupby("GRID_CD")["a"].idxmax()
    best = ov.loc[idx, ["GRID_CD", "SIGUNGU_CD"]].set_index("GRID_CD")["SIGUNGU_CD"]
    # 배정 격자 수 진단(작은 자치구가 면적최대 배정에서 격자를 거의 못 가져가는지 확인)
    cnt = best.value_counts()
    nm = dict(zip(sig["SIGUNGU_CD"], sig["SIGUNGU_NM"]))
    print("  [격자 배정 수] " +
          ", ".join(f"{nm.get(c, c)}={cnt.get(c, 0)}"
                    for c in sig["SIGUNGU_CD"] if str(c).startswith("22")))
    return best


def regional_stat(period, assign):
    """시군구별 dec_pct 중앙값(코드→값)과 격자단위 merge df를 반환.
    dec_pct가 NaN(상위5%=0 등 산정불가)인 격자는 제외."""
    pct = gpd.read_file(PCT_GPKG.format(period=period))[["GRID_CD", "dec_pct"]]
    pct["GRID_CD"] = pct["GRID_CD"].astype(str)
    df = pct.merge(assign.rename("SIGUNGU_CD"), left_on="GRID_CD",
                   right_index=True).dropna(subset=["dec_pct"])
    med = df.groupby("SIGUNGU_CD")["dec_pct"].median()
    return med, df


# 라벨 겹침 보정(EPSG:5179 m; +x=동, +y=북). 렌더 확인 후 값 미세조정.
NUDGE_MAIN = {"경산시": (4000, -3000)}                         # 대구 라벨과 분리
NUDGE_DAEGU = {"서구": (-2500, 300), "중구": (1200, 1200),     # 서구↔중구 분리
               "남구": (1800, 600), "달서구": (-2500, -2000)}  # 남구↔달서구 분리


def draw_main(ax, mr, cmap, norm, label_fs, show_box=True, box_bounds=None):
    """메인 지도(9개 지역) 그리기."""
    mr.plot(ax=ax, column="val", cmap=cmap, norm=norm, edgecolor="#2c2c2c",
            linewidth=1.2, legend=False, missing_kwds={"color": "#eeeeee"})
    for _, r in mr.iterrows():
        c = label_point(r.geometry)
        dx, dy = NUDGE_MAIN.get(r["SIGUNGU_NM"], (0, 0))
        lab = r["SIGUNGU_NM"] + (f"\n{r['val']:.0f}%" if pd.notna(r["val"]) else "")
        ax.annotate(lab, xy=(c.x + dx, c.y + dy), ha="center", va="center", fontsize=label_fs,
                    fontweight="bold", color="#1a1a1a",
                    path_effects=[pe.withStroke(linewidth=3.5, foreground="white")])
    if show_box and box_bounds is not None:
        x0, y0, x1, y1 = box_bounds
        ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fill=False,
                               edgecolor="#e03030", linewidth=3.5, zorder=5))
    ax.set_axis_off()


def draw_daegu(ax, dd, cmap, norm, label_fs, red_border=True):
    """대구 자치구 삽도 그리기."""
    dd.plot(ax=ax, column="val", cmap=cmap, norm=norm, edgecolor="#2c2c2c",
            linewidth=0.9, legend=False, missing_kwds={"color": "#eeeeee"})
    for _, r in dd.iterrows():
        c = label_point(r.geometry)
        dx, dy = NUDGE_DAEGU.get(r["SIGUNGU_NM"], (0, 0))
        lab = r["SIGUNGU_NM"].replace("군위군", "군위").replace("달성군", "달성") \
              + (f"\n{r['val']:.0f}%" if pd.notna(r["val"]) else "")
        ax.annotate(lab, xy=(c.x + dx, c.y + dy), ha="center", va="center", fontsize=label_fs,
                    fontweight="bold", color="#1a1a1a",
                    path_effects=[pe.withStroke(linewidth=2.2, foreground="white")])
    if red_border:
        for s in ax.spines.values():
            s.set_edgecolor("#e03030"); s.set_linewidth(3.5)
    ax.set_xticks([]); ax.set_yticks([])


def main():
    set_korean_font()
    grid = gpd.read_file(GRID_SHP).to_crs("EPSG:5179")
    grid["GRID_CD"] = grid["GRID_CD"].astype(str)
    sig = gpd.read_file(SIGUNGU_SHP, encoding="cp949").to_crs("EPSG:5179")
    sig_t = sig[sig["SIGUNGU_CD"].isin(TARGET_CODES)].copy()

    # 격자→시군구 면적 최대 배정(1회)
    assign = assign_grid_to_sigungu(grid, sig_t)
    print(f"격자 배정 완료: {len(assign):,}개")

    # 메인 지도용 지오메트리: 경북 8개(개별) + 대구 1개(통합)
    gb = sig_t[sig_t["SIGUNGU_CD"].isin(GYEONGBUK_CODES)][["SIGUNGU_CD", "SIGUNGU_NM", "geometry"]].copy()
    daegu_geom = sig_t[sig_t["SIGUNGU_CD"].isin(DAEGU_CODES)].union_all()
    daegu_row = gpd.GeoDataFrame({"SIGUNGU_CD": ["DAEGU"], "SIGUNGU_NM": ["대구광역시"],
                                  "geometry": [daegu_geom]}, crs=sig.crs)
    main_regions = pd.concat([gb, daegu_row], ignore_index=True)
    daegu_districts = sig_t[sig_t["SIGUNGU_CD"].isin(DAEGU_CODES)][
        ["SIGUNGU_CD", "SIGUNGU_NM", "geometry"]].copy()
    # 세분화 버전: 경북 8개 시·군 + 대구 자치구 9개 (대구 통합 안 함)
    fine_regions = pd.concat([gb, daegu_districts], ignore_index=True)

    mr_by_period = {}    # 가로 합본 지도용: period → mr(대구 통합)
    mrf_by_period = {}   # 가로 합본(세분화)용: period → mrf(대구 자치구 분리)
    for period in PERIODS:
        med, df = regional_stat(period, assign)
        daegu_val = df[df["SIGUNGU_CD"].isin(DAEGU_CODES)]["dec_pct"].median()  # 대구 통합=중앙값

        mr = main_regions.copy()
        mr["val"] = mr["SIGUNGU_CD"].map(lambda c: daegu_val if c == "DAEGU" else med.get(c, np.nan))
        mr_by_period[period] = mr
        dd = daegu_districts.copy()
        dd["val"] = dd["SIGUNGU_CD"].map(lambda c: med.get(c, np.nan))
        mrf = fine_regions.copy()                            # 대구 자치구까지 세분화
        mrf["val"] = mrf["SIGUNGU_CD"].map(lambda c: med.get(c, np.nan))
        mrf_by_period[period] = mrf
        dminx, dminy, dmaxx, dmaxy = daegu_geom.bounds

        # 등간격 공통 구간(메인+삽도 전체 값 기준)
        allv = np.concatenate([mr["val"].dropna().values, dd["val"].dropna().values])
        vmin, vmax = float(np.nanmin(allv)), float(np.nanmax(allv))
        bounds = np.linspace(vmin, vmax, N_CLASSES + 1)
        cmap = plt.get_cmap(CMAP, N_CLASSES)
        norm = matplotlib.colors.BoundaryNorm(bounds, cmap.N)

        def add_vlegend(fig, ax_cb):
            ax_cb.set_axis_off()
            sm = matplotlib.cm.ScalarMappable(norm=norm, cmap=cmap); sm.set_array([])
            cb = fig.colorbar(sm, ax=ax_cb, orientation="vertical", fraction=0.6, aspect=16, pad=0.05)
            cb.set_label("불확실성 중앙값 (%)", fontsize=15)
            cb.set_ticks(bounds); cb.set_ticklabels([f"{b:.0f}" for b in bounds])
            cb.ax.tick_params(labelsize=13)

        # ── (A) 메인 + 삽도(옆 배치) + 세로 범례 ──
        fig = plt.figure(figsize=(17, 8.2), facecolor="white")
        gs = fig.add_gridspec(1, 3, width_ratios=[1.7, 1.05, 0.18], wspace=0.0)
        ax = fig.add_subplot(gs[0, 0]); ax_in = fig.add_subplot(gs[0, 1]); ax_cb = fig.add_subplot(gs[0, 2])
        fig.subplots_adjust(left=0.005, right=0.995, top=0.995, bottom=0.005)
        draw_main(ax, mr, cmap, norm, label_fs=17, show_box=True,
                  box_bounds=(dminx, dminy, dmaxx, dmaxy))
        add_north_arrow(ax); add_scale_bar(ax)
        draw_daegu(ax_in, dd, cmap, norm, label_fs=11)
        add_vlegend(fig, ax_cb)
        # 삽도 축척 = 메인 대구 × 확대배율
        INSET_ZOOM = 1.3
        fig.canvas.draw()
        fig_w_in, fig_h_in = fig.get_size_inches()
        mpos = ax.get_position(); mx0, mx1 = ax.get_xlim(); my0, my1 = ax.get_ylim()
        s_main = max((mx1 - mx0) / (mpos.width * fig_w_in), (my1 - my0) / (mpos.height * fig_h_in))
        s_in = s_main / INSET_ZOOM; pad = 0.06
        dw = (dmaxx - dminx) * (1 + 2 * pad); dh = (dmaxy - dminy) * (1 + 2 * pad)
        ax_in.set_xlim(dminx - (dmaxx - dminx) * pad, dmaxx + (dmaxx - dminx) * pad)
        ax_in.set_ylim(dminy - (dmaxy - dminy) * pad, dmaxy + (dmaxy - dminy) * pad)
        ax_in.set_aspect("auto")
        wf = (dw / s_in) / fig_w_in; hf = (dh / s_in) / fig_h_in
        ax_in.set_position([mpos.x0 + mpos.width + 0.005, mpos.y0 + mpos.height / 2 - hf / 2, wf, hf])
        outA = f"{OUT_DIR}/regional_decrease_{period}.png"
        plt.savefig(outA, dpi=200, facecolor="white", bbox_inches="tight", pad_inches=0.02); plt.close(fig)
        print("저장:", outA)

        # ── (B) 삽도 없이, 대구를 자치구로 세분화한 단일 지도 (PPT용) + 세로 범례 ──
        fig = plt.figure(figsize=(13, 8.6), facecolor="white")
        gs = fig.add_gridspec(1, 2, width_ratios=[1, 0.12], wspace=0.0)
        ax = fig.add_subplot(gs[0, 0]); ax_cb = fig.add_subplot(gs[0, 1])
        fig.subplots_adjust(left=0.005, right=0.995, top=0.995, bottom=0.005)
        # 대구 자치구는 라벨이 작게(겹침 방지), 경북 시·군은 크게
        mrf.plot(ax=ax, column="val", cmap=cmap, norm=norm, edgecolor="#2c2c2c",
                 linewidth=1.0, legend=False, missing_kwds={"color": "#eeeeee"})
        for _, r in mrf.iterrows():
            c = label_point(r.geometry)
            is_daegu = r["SIGUNGU_CD"].startswith("22")
            fs = 11 if is_daegu else 18
            lab = r["SIGUNGU_NM"] + (f"\n{r['val']:.0f}%" if pd.notna(r["val"]) else "")
            ax.annotate(lab, xy=(c.x, c.y), ha="center", va="center", fontsize=fs,
                        fontweight="bold", color="#1a1a1a",
                        path_effects=[pe.withStroke(linewidth=3, foreground="white")])
        add_north_arrow(ax); add_scale_bar(ax)
        ax.set_axis_off()
        add_vlegend(fig, ax_cb)
        outB = f"{OUT_DIR}/regional_decrease_{period}_noinset.png"
        plt.savefig(outB, dpi=200, facecolor="white", bbox_inches="tight", pad_inches=0.02); plt.close(fig)
        print("저장:", outB)

        # ── (C) 삽도를 대구 위치에 겹쳐 배치 + 세로 범례 ──
        fig = plt.figure(figsize=(13, 8.6), facecolor="white")
        gs = fig.add_gridspec(1, 2, width_ratios=[1, 0.12], wspace=0.0)
        ax = fig.add_subplot(gs[0, 0]); ax_cb = fig.add_subplot(gs[0, 1])
        fig.subplots_adjust(left=0.005, right=0.995, top=0.995, bottom=0.005)
        draw_main(ax, mr, cmap, norm, label_fs=19, show_box=False)
        add_north_arrow(ax); add_scale_bar(ax)
        add_vlegend(fig, ax_cb)
        fig.canvas.draw()
        fig_w_in, fig_h_in = fig.get_size_inches()
        mpos = ax.get_position(); mx0, mx1 = ax.get_xlim(); my0, my1 = ax.get_ylim()
        # 대구 bbox의 figure 좌표(겹쳐 배치 기준점)
        def data_to_fig(x, y):
            fx = mpos.x0 + (x - mx0) / (mx1 - mx0) * mpos.width
            fy = mpos.y0 + (y - my0) / (my1 - my0) * mpos.height
            return fx, fy
        ZOOM_C = 2.2
        cxd = (dminx + dmaxx) / 2; cyd = (dminy + dmaxy) / 2
        fcx, fcy = data_to_fig(cxd, cyd)
        s_main = max((mx1 - mx0) / (mpos.width * fig_w_in), (my1 - my0) / (mpos.height * fig_h_in))
        s_in = s_main / ZOOM_C; pad = 0.06
        dw = (dmaxx - dminx) * (1 + 2 * pad); dh = (dmaxy - dminy) * (1 + 2 * pad)
        wf = (dw / s_in) / fig_w_in; hf = (dh / s_in) / fig_h_in
        ax_ov = fig.add_axes([fcx - wf / 2, fcy - hf / 2, wf, hf])
        ax_ov.set_xlim(dminx - (dmaxx - dminx) * pad, dmaxx + (dmaxx - dminx) * pad)
        ax_ov.set_ylim(dminy - (dmaxy - dminy) * pad, dmaxy + (dmaxy - dminy) * pad)
        ax_ov.set_aspect("auto")
        draw_daegu(ax_ov, dd, cmap, norm, label_fs=11)
        outC = f"{OUT_DIR}/regional_decrease_{period}_overlay.png"
        plt.savefig(outC, dpi=200, facecolor="white", bbox_inches="tight", pad_inches=0.02); plt.close(fig)
        print("저장:", outC)

        print(f"  [{period}] 지역 중앙값(%): " +
              ", ".join(f"{n}={v:.0f}" for n, v in zip(mr['SIGUNGU_NM'], mr['val']) if pd.notna(v)))

        # ── 검토: 지역별 유효 격자 수 · 중앙값 · 100%(나쁜날 접근0) 격자 비율 ──
        name_map = dict(zip(sig_t["SIGUNGU_CD"], sig_t["SIGUNGU_NM"]))
        print(f"  [{period}] 지역별 유효격자수 / 중앙값 / 100%격자비율")
        for code, sub in df.groupby("SIGUNGU_CD"):
            v = sub["dec_pct"]
            nm = "대구-" + name_map.get(code, code) if str(code).startswith("22") else name_map.get(code, code)
            print(f"    {nm:<10} n={len(v):>4}  중앙값={v.median():5.0f}%  "
                  f"100%격자={100*(v>=99.999).mean():4.0f}%  평균={v.mean():5.0f}%")

    # ── (D) 09시+12시 가로 합본(대구 자치구 세분화) + 하단 가로 범례 (대구 진한 테두리) ──
    SUBT = {"0900": "09:00 기준", "1200": "12:00 기준"}
    allv2 = np.concatenate([mrf_by_period[p]["val"].dropna().values for p in PERIODS])
    vmin2, vmax2 = float(np.nanmin(allv2)), float(np.nanmax(allv2))
    bounds2 = np.linspace(vmin2, vmax2, N_CLASSES + 1)
    cmap2 = plt.get_cmap(CMAP, N_CLASSES)
    norm2 = matplotlib.colors.BoundaryNorm(bounds2, cmap2.N)

    # [빈칸 | 지도 | 범례] — 좌측 빈칸 = 우측 범례칸 폭 → 지도 기준 좌우 여백 동일(가운데 정렬)
    fig = plt.figure(figsize=(15, 6.2), facecolor="white")
    legw = 0.20
    gs = fig.add_gridspec(1, len(PERIODS) + 2,
                          width_ratios=[legw] + [1] * len(PERIODS) + [legw], wspace=-0.02)
    for c, period in enumerate(PERIODS):
        ax = fig.add_subplot(gs[0, c + 1])
        mrp = mrf_by_period[period]                       # 대구 자치구 세분화
        mrp.plot(ax=ax, column="val", cmap=cmap2, norm=norm2, edgecolor="#2c2c2c",
                 linewidth=0.9, legend=False, missing_kwds={"color": EXCL_GRAY})
        # 대구광역시 외곽 진한 테두리(자치구 경계 위에 전체 윤곽)
        gpd.GeoSeries([daegu_geom], crs=mrp.crs).boundary.plot(ax=ax, color="#111111",
                                                               linewidth=3.0, zorder=4)
        for _, r in mrp.iterrows():
            cc = label_point(r.geometry)
            lx, ly = cc.x, cc.y
            if r["SIGUNGU_CD"] == "22520":      # 군위군: 라벨을 남서쪽으로 이동
                lx -= 4000; ly -= 4000
            elif r["SIGUNGU_CD"] == "37560":    # 청도군: 라벨을 남서쪽으로 이동
                lx -= 7500; ly -= 5000
            elif r["SIGUNGU_CD"] == "22010":    # 중구: 오른쪽으로(조금 덜)
                lx += 1500
            elif r["SIGUNGU_CD"] == "22040":    # 남구: 아주 조금 오른쪽
                lx += 1000
            elif r["SIGUNGU_CD"] == "22070":    # 달서구: 북서쪽으로(남구와 분리)
                lx -= 1500; ly += 2000
            elif r["SIGUNGU_CD"] == "37100":    # 경산시: 오른쪽으로(살짝)
                lx += 3000
            is_daegu = r["SIGUNGU_CD"].startswith("22")
            ax.annotate(r["SIGUNGU_NM"], xy=(lx, ly), ha="center", va="center",
                        fontsize=(9 if is_daegu else 15), fontweight="bold", color="#1a1a1a",
                        path_effects=[pe.withStroke(linewidth=2.6, foreground="white")])
        if c == 0:   # 지도당 1개: 맨 왼쪽 첫 패널
            add_north_arrow(ax); add_scale_bar(ax)
        ax.set_title(SUBT[period], fontsize=18, fontweight="bold", pad=4)
        ax.set_axis_off()
    # 오른쪽 세로 직사각형 범례(분위 지도와 동일 구조). 산정 제외 격자가 없으면 회색 칸 생략
    from matplotlib.patches import Patch
    has_excluded = any(mrf_by_period[p]["val"].isna().any() for p in PERIODS)
    leg_handles = classed_legend_handles(bounds2, cmap2, N_CLASSES, "산정 제외",
                                         include_excluded=has_excluded)
    # 맨 아래: 대구광역시 외곽 진한 테두리 표시(지도의 두꺼운 윤곽선과 동일 의미)
    # 위 단계 구간과 간격을 두기 위해 빈 칸 하나를 끼워 넣음
    leg_handles.append(Patch(facecolor="none", edgecolor="none", label=" "))
    leg_handles.append(Patch(facecolor="none", edgecolor="#111111", linewidth=2.5,
                             label="대구광역시"))
    lax = fig.add_subplot(gs[0, -1]); lax.set_axis_off()
    leg = lax.legend(handles=leg_handles,
               title="불확실성\n중앙값 (%)", loc="lower center",
               fontsize=14, title_fontsize=15, frameon=False, handlelength=1.6,
               handleheight=1.6, labelspacing=0.0, borderaxespad=0.0, handletextpad=0.6)
    leg._legend_box.sep = 12
    leg.get_title().set_ha("center")
    fig.subplots_adjust(top=0.96, bottom=0.03, left=0.01, right=0.99)
    outD = f"{OUT_DIR}/regional_decrease_combined.png"
    plt.savefig(outD, dpi=200, facecolor="white"); plt.close(fig)
    print("저장:", outD)


if __name__ == "__main__":
    main()
