"""
compute_g2sfca_timeseries.py가 만든 날짜별(perdate/<시간대>) 결과를 모아
시간대(09:00, 12:00)별로 격자(Step2)·시설(Step1)의 42일 분포 분위를 집계하고,
(1) 분위 접근성 지도 6장(시간대 2 × p05/p50/p95), 공통 색상 스케일
(2) 시간대별 '상위5%(p95) 대비 하위5%(p05) 상대 감소율(%)' 비교 지도 2장
을 생성한다.

- 각 날짜 결과는 모든 격자/시설 포함(도달 없음=0) → 분위는 '0 포함 42일' 기준.
- 해석(B): 격자별 2SFCA 접근성 점수의 날짜 간 분포.
    p05 = 하위 5%(나쁜 날), p50 = 중앙값, p95 = 상위 5%(좋은 날).
- 상대 감소율(%) = (p95 - p05) / p95 * 100  (p95=0 격자는 산정 불가 → 회색).

실행:
  conda activate <env>
  python aggregate_g2sfca_timeseries.py
"""
import os
import glob

import numpy as np
import geopandas as gpd
import pandas as pd

import matplotlib
matplotlib.use("Agg")  # 서버(헤드리스)에서 저장 전용
import matplotlib.pyplot as plt
import matplotlib.patheffects as pe
from matplotlib.patches import Patch

# 임계 통행시간 d0(분). compute와 동일하게 환경변수 D0_MIN로 선택(기본 60).
D0_MIN = int(os.environ.get("D0_MIN", "60"))
OUT_DIR = "data/g2sfca_timeseries" if D0_MIN == 60 else f"data/g2sfca_timeseries_{D0_MIN}min"
PERDATE_DIR = f"{OUT_DIR}/perdate"
SIGUNGU_SHP = "data/BND_SIGUNGU_PG/BND_SIGUNGU_PG.shp"
GRID_SHP = "data/grid_1km_population_daegugyeongbuk/grid_1km_population_daegugyeongbuk.shp"
EXCLUDED_COLOR = "#b0b0b0"  # 인구 0(분석 제외) 격자 표시색(회색, 색상 팔레트와 구분)
ZERO_COLOR = "#fc9272"      # 접근성=0 격자 표시색(빨강, 별도 구분)
# 접근성 값>0 격자의 5단계 단계구분 색: ColorBrewer Blues 5-class (낮음→높음)
BLUES_HEX = ["#eff3ff", "#bdd7e7", "#6baed6", "#3182bd", "#08519c"]
# 지역 라벨용 코드(대구=통합 1라벨, 경북=시·군 개별)
DAEGU_CODES = ["22010", "22020", "22030", "22040", "22050", "22060", "22070", "22510", "22520"]
GYEONGBUK_CODES = ["37050", "37030", "37070", "37100", "37560", "37570", "37580", "37590"]


def percentile_legend_handles(cmap_p, norm_p):
    """접근성 분위 지도 범례 핸들(높은 구간→낮은 구간 → 접근성 0 → 분석 제외)."""
    from matplotlib.patches import Patch
    b = np.asarray(norm_p.boundaries, dtype=float)
    n = len(b) - 1
    def fmt(x):
        return f"{x:.0f}" if abs(x) >= 10 else f"{x:.1f}"
    handles = []
    for i in range(n - 1, -1, -1):       # 높은 구간부터
        lab = f"{fmt(b[i])} 이상" if i == n - 1 else f"{fmt(b[i])}–{fmt(b[i+1])}"
        handles.append(Patch(facecolor=cmap_p(i), edgecolor="none", label=lab))
    handles.append(Patch(facecolor=ZERO_COLOR, edgecolor="none", label="0"))
    handles.append(Patch(facecolor=EXCLUDED_COLOR, edgecolor="none", label="분석 제외"))
    return handles


def classed_legend_handles(bounds, cmap, excluded_label="산정 제외", include_excluded=True):
    """등간격 구간 직사각형 범례 핸들(높은 구간→낮은 구간 → 회색 제외). 분위 지도와 동일 구조."""
    from matplotlib.patches import Patch
    b = np.asarray(bounds, dtype=float)
    n = len(b) - 1
    handles = []
    for i in range(n - 1, -1, -1):
        handles.append(Patch(facecolor=cmap(i / (n - 1)), edgecolor="none",
                             label=f"{b[i]:.0f}–{b[i+1]:.0f}"))
    if include_excluded:
        handles.append(Patch(facecolor=EXCLUDED_COLOR, edgecolor="none", label=excluded_label))
    return handles


def _largest_part(geom):
    g = geom
    if g.geom_type == "MultiPolygon":
        g = max(g.geoms, key=lambda p: p.area)
    return g


def region_label_rows(target_gdf):
    """지역 라벨 (이름, x, y) 목록. 대구는 자치구 통합 1개 라벨, 경북은 시·군 개별."""
    rows = []
    dg = target_gdf[target_gdf["SIGUNGU_CD"].isin(DAEGU_CODES)]
    if len(dg):
        geom = dg.union_all() if hasattr(dg, "union_all") else dg.unary_union
        pt = _largest_part(geom).representative_point()
        rows.append(("대구광역시", pt.x, pt.y))
    for _, r in target_gdf[target_gdf["SIGUNGU_CD"].isin(GYEONGBUK_CODES)].iterrows():
        pt = _largest_part(r.geometry).representative_point()
        x, y = pt.x, pt.y
        if r["SIGUNGU_CD"] == "37560":   # 청도군: 라벨 남서쪽으로 이동(경계 밖 치우침 방지)
            x -= 4000; y -= 4000
        rows.append((r["SIGUNGU_NM"], x, y))
    return rows


def draw_region_labels(ax, rows, fs):
    """지역 라벨을 흰색 테두리와 함께 그린다(경계·배경과 구분)."""
    for nm, x, y in rows:
        ax.annotate(nm, xy=(x, y), ha="center", va="center", fontsize=fs,
                    fontweight="bold", color="#1a1a1a",
                    path_effects=[pe.withStroke(linewidth=2.6, foreground="white")])


def _nice_len(width_m):
    """축척 막대 길이: 지도 폭의 약 28% 이하에서 가장 큰 '깔끔한' 거리(m)."""
    target = width_m * 0.28
    cands = [5000, 10000, 20000, 25000, 50000, 100000]
    ok = [c for c in cands if c <= target]
    return ok[-1] if ok else cands[0]


def add_north_arrow(ax, loc=(0.93, 0.86)):
    """방위표(N, 북쪽 위) — 축(ax)당 1개. transAxes 좌표."""
    x, y = loc
    ax.annotate("", xy=(x, y + 0.10), xytext=(x, y), xycoords="axes fraction",
                arrowprops=dict(arrowstyle="-|>", color="#1a1a1a", lw=2), zorder=6)
    ax.text(x, y + 0.115, "N", transform=ax.transAxes, ha="center", va="bottom",
            fontsize=11, fontweight="bold", zorder=6,
            path_effects=[pe.withStroke(linewidth=2, foreground="white")])


def add_scale_bar(ax, loc=(0.06, 0.05)):
    """축척 막대 — 축(ax)당 1개. 좌표계는 미터(EPSG:5179) 가정."""
    x0, x1 = ax.get_xlim(); y0, y1 = ax.get_ylim()
    L = _nice_len(x1 - x0)
    bx = x0 + (x1 - x0) * loc[0]; by = y0 + (y1 - y0) * loc[1]
    ax.plot([bx, bx + L], [by, by], color="#1a1a1a", lw=3, solid_capstyle="butt", zorder=6)
    ax.text(bx + L / 2, by + (y1 - y0) * 0.015, f"{int(L / 1000)} km",
            ha="center", va="bottom", fontsize=9, fontweight="bold", zorder=6,
            path_effects=[pe.withStroke(linewidth=2, foreground="white")])
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1)

PERIODS = {"0900": "09:00 출발", "1200": "12:00 출발"}
PCTLS = [5, 50, 95]
# 계산 백분위수(q) → (표시명, 초과확률 기준 P-코드)
#  q=95(높은 값, 좋은 날) = '상위 5%' → 초과확률 5% → P05
#  q=5 (낮은 값, 나쁜 날) = '하위 5%' → 초과확률 95% → P95
DISPLAY = {5: ("하위 5%", "P95"), 50: ("중앙값", "P50"), 95: ("상위 5%", "P05")}
SCALE = 1000   # 설명 편의를 위해 G2SFCA 값에 곱하는 배율(지도·요약 표시용; 지니·감소율은 배율 무관)
TARGET_CODES = [
    "22010", "22020", "22030", "22040", "22050", "22060", "22070", "22510", "22520",
    "37050", "37030", "37070", "37100", "37560", "37570", "37580", "37590",
]


def set_korean_font():
    from matplotlib import font_manager as fm
    for name in ["NanumGothic", "Noto Sans CJK KR", "Noto Sans KR", "Malgun Gothic",
                 "AppleGothic", "UnDotum", "NanumBarunGothic"]:
        if name in {f.name for f in fm.fontManager.ttflist}:
            plt.rcParams["font.family"] = name
            break
    else:
        print("[경고] 한글 폰트를 못 찾음 — 지도 제목의 한글이 깨질 수 있음")
    plt.rcParams["axes.unicode_minus"] = False


def load_perdate(period, kind, id_col, val_col):
    """perdate/<period>/{kind}_YYYYMMDD.csv 들을 모아 (id × date) 와이드 테이블 반환."""
    files = sorted(glob.glob(f"{PERDATE_DIR}/{period}/{kind}_*.csv"))
    if not files:
        raise SystemExit(f"[오류] {PERDATE_DIR}/{period}/{kind}_*.csv 없음 — compute 먼저 실행")
    cols = {}
    for f in files:
        date = os.path.basename(f).split("_")[1].split(".")[0]
        cols[date] = pd.read_csv(f, dtype={id_col: str}).set_index(id_col)[val_col]
    wide = pd.DataFrame(cols)
    wide.index = wide.index.astype(str)
    print(f"[{period}] {kind}: {len(files)}일치, {len(wide)}개 {id_col}")
    return wide


def add_percentiles(wide):
    """행(id)별 날짜 축 분위 p05/p50/p95 + 상대 감소율(%) 계산."""
    arr = wide.to_numpy(dtype=float)
    out = pd.DataFrame(index=wide.index)
    out["n_days"] = np.isfinite(arr).sum(axis=1)
    for p in PCTLS:
        out[f"p{p:02d}"] = np.nanpercentile(arr, p, axis=1)
    # 상대 감소율(%): (p95 - p05)/p95*100, p95<=0 이면 정의 불가(NaN → 지도에서 회색)
    with np.errstate(divide="ignore", invalid="ignore"):
        dec = (out["p95"] - out["p05"]) / out["p95"] * 100.0
    out["dec_pct"] = dec.where(out["p95"] > 0, np.nan)
    return out


def load_excluded():
    """인구 0(분석 제외) 격자(전체 격자 중 TOT_POP>0 이 아닌 것)."""
    full = gpd.read_file(GRID_SHP)
    return full[~(full["TOT_POP"] > 0)]


def gini(values, weights=None):
    """지니계수(0 포함). weights 주면 인구가중. 전부 0이면 NaN."""
    x = np.asarray(values, dtype=float)
    mask = np.isfinite(x)
    w = np.ones_like(x) if weights is None else np.asarray(weights, dtype=float)
    mask &= np.isfinite(w)
    x, w = x[mask], np.clip(w[mask], 0, None)
    if w.sum() == 0 or (x * w).sum() == 0:
        return float("nan")
    order = np.argsort(x, kind="mergesort")
    x, w = x[order], w[order]
    cw = np.concatenate([[0.0], np.cumsum(w) / w.sum()])
    cxw = np.concatenate([[0.0], np.cumsum(w * x) / (w * x).sum()])
    return float(1.0 - np.sum((cw[1:] - cw[:-1]) * (cxw[1:] + cxw[:-1])))


def gini_ci(values, weights=None, B=500, seed=0):
    """지니계수와 부트스트랩 95% 신뢰구간(격자 재표집)."""
    x = np.asarray(values, dtype=float)
    w = None if weights is None else np.asarray(weights, dtype=float)
    g = gini(x, w)
    n = len(x)
    rng = np.random.default_rng(seed)
    boots = [gini(x[idx], None if w is None else w[idx])
             for idx in (rng.integers(0, n, n) for _ in range(B))]
    lo, hi = np.nanpercentile(boots, [2.5, 97.5])
    return g, lo, hi


def gini_diff_ci(x_a, x_b, weights=None, B=500, seed=0):
    """두 분포 지니 차이(gini_b - gini_a)의 짝지은(paired) 부트스트랩 95% CI.
    같은 격자 표본을 양쪽에 동일 적용 → 상관을 반영한 차이 검정.
    CI가 0을 포함하지 않으면 유의미한 차이."""
    xa = np.asarray(x_a, dtype=float); xb = np.asarray(x_b, dtype=float)
    w = None if weights is None else np.asarray(weights, dtype=float)
    d = gini(xb, w) - gini(xa, w)
    n = len(xa); rng = np.random.default_rng(seed); diffs = []
    for _ in range(B):
        idx = rng.integers(0, n, n)
        wi = None if w is None else w[idx]
        diffs.append(gini(xb[idx], wi) - gini(xa[idx], wi))
    lo, hi = np.nanpercentile(diffs, [2.5, 97.5])
    return d, lo, hi


def main():
    set_korean_font()

    sigungu = gpd.read_file(SIGUNGU_SHP, encoding="cp949")
    demand0 = gpd.read_file(f"{OUT_DIR}/demand_ref.gpkg").set_index("GRID_CD")
    demand0.index = demand0.index.astype(str)
    crs = demand0.crs
    target = sigungu[sigungu["SIGUNGU_CD"].isin(TARGET_CODES)].to_crs(crs)
    region_rows = region_label_rows(target)   # 지역 라벨 좌표(대구 통합 + 경북 시·군)
    # 표시용 경계: 대구는 자치구 통합(내부 경계 제거) + 경북 시·군 개별
    _dg_union = target[target["SIGUNGU_CD"].isin(DAEGU_CODES)].union_all()
    _gb_geoms = list(target[target["SIGUNGU_CD"].isin(GYEONGBUK_CODES)].geometry)
    display_bnd = gpd.GeoSeries([_dg_union] + _gb_geoms, crs=crs)
    excluded = load_excluded().to_crs(crs)
    print(f"인구 0(분석 제외) 격자: {len(excluded)}개 (회색 표시)")

    supply0 = gpd.read_file(f"{OUT_DIR}/supply_ref.gpkg").set_index("id")
    supply0.index = supply0.index.astype(str)

    grids = {}   # period -> GeoDataFrame(p05,p50,p95,dec_pct,geometry,TOT_POP)
    for period in PERIODS:
        gwide = load_perdate(period, "step2", "GRID_CD", "G2SFCA") * SCALE   # 설명 편의 ×1000
        gpct = add_percentiles(gwide)
        g = demand0[["TOT_POP", "geometry"]].join(gpct, how="left")
        g.reset_index().to_file(f"{OUT_DIR}/g2sfca_ts_grid_percentiles_{period}.gpkg", driver="GPKG")
        grids[period] = g

        # ── 진단: G2SFCA=0 비율 ──
        arr = gwide.to_numpy(dtype=float)
        byday_zero = (arr == 0).mean(axis=0)   # 날짜별 0 격자 비율
        always_zero = (np.nanmax(arr, axis=1) == 0).mean() * 100   # 42일 내내 0(완전 미도달)
        print(f"[{period}] 42일 내내 G2SFCA=0 (완전 미도달) 격자: {always_zero:.1f}%")
        print(f"[{period}] 일평균 G2SFCA=0 격자 비율: {np.nanmean(byday_zero)*100:.1f}% "
              f"(일자별 {np.nanmin(byday_zero)*100:.1f}~{np.nanmax(byday_zero)*100:.1f}%)")
        for q in PCTLS:
            name, pcode = DISPLAY[q]
            print(f"      {name}({pcode}) 값=0 격자 비율: {(g[f'p{q:02d}']==0).mean()*100:.1f}%")
        # 시설(Step1)도 저장(지도는 격자만, 시설은 데이터로 보관)
        fpct = add_percentiles(load_perdate(period, "step1", "FAC_ID", "step1") * SCALE)
        keep = [c for c in ["N_DOCTOR", "FAC_NM", "FAC_TYPE", "geometry"] if c in supply0.columns]
        supply0[keep].join(fpct, how="left").reset_index().to_file(
            f"{OUT_DIR}/g2sfca_ts_facility_percentiles_{period}.gpkg", driver="GPKG")

    # ── (1) 분위 접근성 지도 (2행[시간대] × 3열[분위]) — 단계구분도 2종: 등간격 / Natural Breaks ──
    allvals = np.concatenate([grids[p][[f"p{q:02d}" for q in PCTLS]].to_numpy(dtype=float).ravel()
                              for p in PERIODS])
    finite = allvals[np.isfinite(allvals)]
    vmax = np.nanpercentile(finite[finite > 0], 98) if np.any(finite > 0) else 1.0
    N_CLASSES = 5

    def plot_percentile_grid(cmap_p, norm_p, out_path, extend="max"):
        """6장(시간대×분위) 단계구분도 생성. 모든 패널 동일 구간(norm_p)."""
        # [빈칸 | 지도3열 | 범례] — 좌우 빈 폭 동일 → 지도 블록이 figure 정중앙, 범례는 우측 하단
        fig = plt.figure(figsize=(23, 12), facecolor="white")
        side = 0.40   # 좌(빈칸)·우(범례) 열 폭(지도 1열=1.0 기준)
        gs = fig.add_gridspec(len(PERIODS), 5, width_ratios=[side, 1, 1, 1, side],
                              wspace=0.02, hspace=0.12)
        # 논문 삽입용: 전체 제목 없음(패널별 '09:00 · 상위 5%(P05)' 라벨은 유지)
        for r, period in enumerate(PERIODS):
            g = grids[period]
            for c, q in enumerate(PCTLS):
                ax = fig.add_subplot(gs[r, c + 1])   # 지도는 가운데 3열(인덱스 1~3)
                if len(excluded):
                    excluded.plot(ax=ax, color=EXCLUDED_COLOR, edgecolor="none", zorder=0)
                g.plot(ax=ax, column=f"p{q:02d}", cmap=cmap_p, norm=norm_p,
                       legend=False, edgecolor="none", zorder=1)
                z = g[g[f"p{q:02d}"] == 0]
                if len(z):
                    z.plot(ax=ax, color=ZERO_COLOR, edgecolor="none", zorder=1.5)
                display_bnd.boundary.plot(ax=ax, color="#2c2c2c", linewidth=1.0, zorder=2)
                draw_region_labels(ax, region_rows, fs=8)
                if r == 0 and c == 0:   # 지도당 1개: 맨 왼쪽 첫(좌상단) 패널
                    add_north_arrow(ax); add_scale_bar(ax)
                name, pcode = DISPLAY[q]
                ax.set_title(f"{PERIODS[period]} · {name} ({pcode})",
                             fontsize=15, fontweight="bold", pad=4)
                ax.set_axis_off(); ax.set_anchor("N")
        # 범례: 오른쪽 열의 하단에 배치, 제목·부제·라벨 가운데 정렬
        lax = fig.add_subplot(gs[:, 4]); lax.set_axis_off()
        leg = lax.legend(handles=percentile_legend_handles(cmap_p, norm_p),
                   title="접근성 지수\n(1,000명당 의사 수)", loc="lower center", fontsize=15, title_fontsize=16, frameon=False,
                   handlelength=1.8, handleheight=1.8, labelspacing=0.0,
                   borderaxespad=0.0, handletextpad=0.6)
        leg._legend_box.sep = 14
        leg.get_title().set_ha("center")
        fig.subplots_adjust(top=0.96, bottom=0.02, left=0.015, right=0.985)
        plt.savefig(out_path, dpi=160, facecolor="white"); plt.close(fig)
        print("저장:", out_path)

    def plot_percentile_grid_3x2(cmap_p, norm_p, out_path, extend="max"):
        """분위 지도를 3행(분위: P05→P50→P95) × 2열(시간대: 09:00, 12:00)로 배치.
        [빈칸 | 지도2열 | 범례] — 좌우 빈 폭 동일 → 지도 블록 정중앙, 범례 우측."""
        periods = list(PERIODS)
        fig = plt.figure(figsize=(13, 17), facecolor="white")
        side = 0.26   # 좌(빈칸)·우(범례) 열 폭(지도 1열=1.0 기준)
        gs = fig.add_gridspec(len(PCTLS), 4, width_ratios=[side, 1, 1, side],
                              wspace=0.01, hspace=0.015)
        # 행=분위(높은 접근성 P05가 맨 위), 열=시간대
        for r, q in enumerate(PCTLS[::-1]):          # [95,50,5] → P05(상위), P50, P95(하위)
            for c, period in enumerate(periods):
                g = grids[period]
                ax = fig.add_subplot(gs[r, c + 1])   # 지도는 가운데 2열(인덱스 1~2)
                if len(excluded):
                    excluded.plot(ax=ax, color=EXCLUDED_COLOR, edgecolor="none", zorder=0)
                g.plot(ax=ax, column=f"p{q:02d}", cmap=cmap_p, norm=norm_p,
                       legend=False, edgecolor="none", zorder=1)
                z = g[g[f"p{q:02d}"] == 0]
                if len(z):
                    z.plot(ax=ax, color=ZERO_COLOR, edgecolor="none", zorder=1.5)
                display_bnd.boundary.plot(ax=ax, color="#2c2c2c", linewidth=1.0, zorder=2)
                draw_region_labels(ax, region_rows, fs=8)
                if r == 0 and c == 0:   # 지도당 1개: 좌상단 패널
                    add_north_arrow(ax); add_scale_bar(ax)
                name, pcode = DISPLAY[q]
                ax.set_title(f"{PERIODS[period]} · {name} ({pcode})",
                             fontsize=15, fontweight="bold", pad=4)
                ax.set_axis_off(); ax.set_anchor("N")
        lax = fig.add_subplot(gs[:, 3]); lax.set_axis_off()
        leg = lax.legend(handles=percentile_legend_handles(cmap_p, norm_p),
                   title="접근성 지수\n(1,000명당 의사 수)", loc="lower center",
                   bbox_to_anchor=(0.5, 0.10), fontsize=14,
                   title_fontsize=15, frameon=False, handlelength=1.8, handleheight=1.8,
                   labelspacing=0.0, borderaxespad=0.0, handletextpad=0.6)
        leg._legend_box.sep = 14
        leg.get_title().set_ha("center")
        fig.subplots_adjust(top=0.995, bottom=0.005, left=0.005, right=0.995)
        plt.savefig(out_path, dpi=160, facecolor="white",
                    bbox_inches="tight", pad_inches=0.05); plt.close(fig)
        print("저장:", out_path)

    def plot_percentile_grid_sharedlegend(cmap_p, norm_p, out_path, extend="max"):
        """6장 + 오른쪽에 공통 범례 1개(크게). 패널별 컬러바 없음."""
        # 지도 종횡비(가로로 넓음)에 맞춰 figure 높이를 잡아 셀 내 letterbox·행 겹침 방지
        # 하단에 가로 공통 범례 행을 추가
        # [빈칸 | 지도3열 | 범례] — 좌우 빈 폭 동일 → 지도 블록 정중앙, 범례 우측 하단
        fig = plt.figure(figsize=(23, 11), facecolor="white")
        side = 0.40
        gs = fig.add_gridspec(len(PERIODS), 5, width_ratios=[side, 1, 1, 1, side],
                              wspace=0.02, hspace=0.12)
        fig.suptitle("Gaussian 2SFCA 의료접근성 분위 (평일 42일)",
                     fontsize=26, fontweight="bold", y=0.99)
        for r, period in enumerate(PERIODS):
            g = grids[period]
            for c, q in enumerate(PCTLS):
                ax = fig.add_subplot(gs[r, c + 1])
                if len(excluded):
                    excluded.plot(ax=ax, color=EXCLUDED_COLOR, edgecolor="none", zorder=0)
                g.plot(ax=ax, column=f"p{q:02d}", cmap=cmap_p, norm=norm_p,
                       legend=False, edgecolor="none", zorder=1)
                z = g[g[f"p{q:02d}"] == 0]
                if len(z):
                    z.plot(ax=ax, color=ZERO_COLOR, edgecolor="none", zorder=1.5)
                display_bnd.boundary.plot(ax=ax, color="#2c2c2c", linewidth=1.0, zorder=2)
                draw_region_labels(ax, region_rows, fs=8)
                if r == 0 and c == 0:   # 지도당 1개: 맨 왼쪽 첫(좌상단) 패널
                    add_north_arrow(ax); add_scale_bar(ax)
                name, pcode = DISPLAY[q]
                ax.set_title(f"{PERIODS[period]} · {name} ({pcode})",
                             fontsize=16, fontweight="bold", pad=6)
                ax.set_axis_off(); ax.set_anchor("N")
        lax = fig.add_subplot(gs[:, 4]); lax.set_axis_off()
        leg = lax.legend(handles=percentile_legend_handles(cmap_p, norm_p),
                   title="접근성 지수\n(1,000명당 의사 수)", loc="lower center", fontsize=16, title_fontsize=17, frameon=False,
                   handlelength=1.8, handleheight=1.8, labelspacing=0.0,
                   borderaxespad=0.0, handletextpad=0.6)
        leg._legend_box.sep = 16
        leg.get_title().set_ha("center")
        fig.subplots_adjust(top=0.90, bottom=0.03, left=0.015, right=0.985)
        plt.savefig(out_path, dpi=160, facecolor="white"); plt.close(fig)
        print("저장:", out_path)

    # 단계구분: 색상 Blues 단일, 구간 분류는 등간격(Equal Interval)으로 확정.
    # 6개 패널 공통 스케일 — 전체 양수 값의 0~98분위를 5개 등간격 구간으로 분할.
    cmap_blue = matplotlib.colors.ListedColormap(BLUES_HEX)
    bounds_eq = np.linspace(0.0, vmax, N_CLASSES + 1)
    norm_eq = matplotlib.colors.BoundaryNorm(bounds_eq, cmap_blue.N)
    print(f"[분위 지도/등간격] 경계={np.round(bounds_eq, 3)}")
    plot_percentile_grid(cmap_blue, norm_eq,
                         f"{OUT_DIR}/g2sfca_ts_grid_percentile_maps.png", extend="max")
    # 추가: 3행(분위) × 2열(시간대) 세로 배치본
    plot_percentile_grid_3x2(cmap_blue, norm_eq,
                         f"{OUT_DIR}/g2sfca_ts_grid_percentile_maps_3x2.png", extend="max")

    # ── (2) 시간대별 상대 감소율(%) 가로 합본 — [빈칸|지도|범례] (분위 지도와 동일 범례 구조) ──
    SUBT = {"0900": "09:00 기준", "1200": "12:00 기준"}
    bounds = [0, 20, 40, 60, 80, 100]
    cmap = plt.get_cmap("OrRd")
    norm = matplotlib.colors.BoundaryNorm(bounds, cmap.N)
    # [빈칸 | 지도 | 범례] — 좌측 빈칸 = 우측 범례칸 폭 → 지도 기준 좌우 여백 동일(가운데 정렬)
    fig = plt.figure(figsize=(15, 6.2), facecolor="white")
    legw = 0.20
    gs = fig.add_gridspec(1, len(PERIODS) + 2,
                          width_ratios=[legw] + [1] * len(PERIODS) + [legw], wspace=-0.02)
    for c, period in enumerate(PERIODS):
        ax = fig.add_subplot(gs[0, c + 1])
        g = grids[period]
        if len(excluded):
            excluded.plot(ax=ax, color=EXCLUDED_COLOR, edgecolor="none", zorder=0)
        g.plot(ax=ax, column="dec_pct", cmap=cmap, norm=norm, legend=False,
               edgecolor="none", zorder=1, missing_kwds={"color": EXCLUDED_COLOR})
        display_bnd.boundary.plot(ax=ax, color="#2c2c2c", linewidth=1.0, zorder=2)
        draw_region_labels(ax, region_rows, fs=11)
        if c == 0:   # 지도당 1개: 맨 왼쪽 첫 패널
            add_north_arrow(ax); add_scale_bar(ax)
        ax.set_title(SUBT[period], fontsize=18, fontweight="bold", pad=4)
        ax.set_axis_off()
    lax = fig.add_subplot(gs[0, -1]); lax.set_axis_off()
    leg = lax.legend(handles=classed_legend_handles(bounds, cmap, "분석 제외"),
               title="불확실성\n(%)", loc="lower center",
               fontsize=14, title_fontsize=15, frameon=False, handlelength=1.6,
               handleheight=1.6, labelspacing=0.0, borderaxespad=0.0, handletextpad=0.6)
    leg._legend_box.sep = 12
    leg.get_title().set_ha("center")
    # tight 크롭 금지(범례까지 크롭돼 지도가 안 가운데 옴) → 수동 여백, 상하만 bbox로 다듬지 않음
    fig.subplots_adjust(top=0.96, bottom=0.03, left=0.01, right=0.99)
    out2 = f"{OUT_DIR}/g2sfca_ts_decrease_maps.png"
    plt.savefig(out2, dpi=160, facecolor="white"); plt.close(fig)
    print("저장:", out2)

    # (지니계수 출력은 일단 제외 — gini/gini_ci/gini_diff_ci 함수는 보존, 필요시 재활성화)

    # ── 상대 감소율 100% 격자: 상위5%(P05)>0 이지만 하위5%(P95)=0 → 나쁜 날 접근성 완전 소실 ──
    print("\n[상대 감소율 100% 격자]  좋은 날엔 접근 가능하나 나쁜 날엔 접근성 0")
    for period in PERIODS:
        g = grids[period]
        n_demand = len(g)
        full = (g["p95"] > 0) & (g["p05"] == 0)        # p95=상위5%(P05), p05=하위5%(P95)
        calc = g["dec_pct"].notna()                     # 감소율 산정 대상(상위5%>0)
        n_full, n_calc = int(full.sum()), int(calc.sum())
        pop_full = int(g.loc[full, "TOT_POP"].sum())
        print(f"  {PERIODS[period]}: {n_full}개 격자 "
              f"(전체 수요격자의 {n_full/n_demand*100:.1f}%, 감소율 산정격자의 {n_full/max(n_calc,1)*100:.1f}%) "
              f"| 해당 격자 인구 {pop_full:,}명")

    # 상대 감소율 중앙값·평균 비교 (산정 대상=상위5%>0 격자)
    print("\n[상대 감소율(%) 중앙값 vs 평균]  (상위5%(P05)>0 인 격자 기준)")
    for period in PERIODS:
        d = grids[period]["dec_pct"].dropna()
        print(f"  {PERIODS[period]}: 중앙값 {d.median():.1f}% · 평균 {d.mean():.1f}% "
              f"· 표준편차 {d.std():.1f}% (n={len(d):,})")

    # ── 지니계수(로렌츠 곡선) 선그래프: 시간대별 2장, P05·P95 × 인구가중/격자가중 ──
    #   선1=인구 기준(인구수 가중), 선2=격자 기준(격자 동등 가중). 1km 동일면적이라
    #   인구밀도 가중은 인구 가중과 동일해지므로 '격자(면적) 기준'을 비교선으로 사용.
    print("\n[지니계수] 접근성 공간 불평등 (로렌츠, 0 포함)")
    for period in PERIODS:
        g = grids[period]
        fig, ax = plt.subplots(figsize=(6.5, 5.5), facecolor="white")
        xpos = [0, 1]
        xticklab = [f"상위 5%\n(P05)", f"하위 5%\n(P95)"]
        gini_pop = [gini(g["p95"].values, g["TOT_POP"].values),   # P05=상위5%=계산상 95분위
                    gini(g["p05"].values, g["TOT_POP"].values)]    # P95=하위5%=계산상 5분위
        gini_grid = [gini(g["p95"].values), gini(g["p05"].values)]
        ax.plot(xpos, gini_pop, "o-", lw=2.5, ms=9, color="#c0392b", label="인구 기준")
        ax.plot(xpos, gini_grid, "s--", lw=2.5, ms=9, color="#2c6fbb", label="격자 기준")
        for xv, yv in zip(xpos, gini_pop):
            ax.annotate(f"{yv:.3f}", (xv, yv), textcoords="offset points", xytext=(0, 10),
                        ha="center", fontsize=11, color="#c0392b", fontweight="bold")
        for xv, yv in zip(xpos, gini_grid):
            ax.annotate(f"{yv:.3f}", (xv, yv), textcoords="offset points", xytext=(0, -16),
                        ha="center", fontsize=11, color="#2c6fbb", fontweight="bold")
        ax.set_xticks(xpos); ax.set_xticklabels(xticklab, fontsize=12)
        ax.set_xlim(-0.3, 1.3)
        ax.set_ylabel("지니계수", fontsize=13)
        ax.set_title(f"접근성 지니계수 — {PERIODS[period]}", fontsize=15, fontweight="bold")
        ax.grid(axis="y", linestyle=":", alpha=0.6)
        ax.legend(fontsize=12, loc="best")
        plt.tight_layout()
        out = f"{OUT_DIR}/g2sfca_ts_gini_{period}.png"
        plt.savefig(out, dpi=180, facecolor="white", bbox_inches="tight"); plt.close(fig)
        print(f"  저장: {out}  | 인구기준 P05={gini_pop[0]:.3f} P95={gini_pop[1]:.3f} "
              f"| 격자기준 P05={gini_grid[0]:.3f} P95={gini_grid[1]:.3f}")

    # 요약
    for period in PERIODS:
        print(f"\n[{PERIODS[period]}] 격자 분위·감소율 요약 "
              f"(p95=상위5%/P05, p05=하위5%/P95)")
        print(grids[period][["p05", "p50", "p95", "dec_pct"]].describe().round(4).to_string())


if __name__ == "__main__":
    main()
