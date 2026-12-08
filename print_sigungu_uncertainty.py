"""시군별 불확실성(dec_pct) 중앙값 출력(임시 조회용, 그림 3(b) 수치 확인).
대구는 자치구 통합. dec_pct가 NaN(상위5%=0 등 산정불가)인 격자는 제외.
실행: conda activate GTFS; D0_MIN=100 python print_sigungu_uncertainty.py"""
import os
import geopandas as gpd
import numpy as np

D0_MIN = int(os.environ.get("D0_MIN", "100"))
TS_DIR = "data/g2sfca_timeseries" if D0_MIN == 60 else f"data/g2sfca_timeseries_{D0_MIN}min"
SIG = "data/BND_SIGUNGU_PG/BND_SIGUNGU_PG.shp"
TARGET = ["22010", "22020", "22030", "22040", "22050", "22060", "22070", "22510", "22520",
          "37050", "37030", "37070", "37100", "37560", "37570", "37580", "37590"]

sig = gpd.read_file(SIG, encoding="cp949").to_crs("EPSG:5179")
sig = sig[sig["SIGUNGU_CD"].isin(TARGET)]

for period in ["0900", "1200"]:
    gpkg = f"{TS_DIR}/g2sfca_ts_grid_percentiles_{period}.gpkg"
    g = gpd.read_file(gpkg).to_crs("EPSG:5179")
    g["GRID_CD"] = g["GRID_CD"].astype(str)
    ov = gpd.overlay(g[["GRID_CD", "dec_pct", "geometry"]],
                     sig[["SIGUNGU_CD", "SIGUNGU_NM", "geometry"]], how="intersection")
    ov["a"] = ov.geometry.area
    best = ov.loc[ov.groupby("GRID_CD")["a"].idxmax()].copy()
    best = best.dropna(subset=["dec_pct"])      # 산정 가능한 격자만
    best["REG"] = np.where(best["SIGUNGU_CD"].str.startswith("22"), "대구광역시", best["SIGUNGU_NM"])
    med = best.groupby("REG")["dec_pct"].median().sort_values().round(1)
    print(f"\n===== {period} 시군별 불확실성(상대 감소율) 중앙값 (%) — 낮은 순 =====")
    print(med.to_string())
