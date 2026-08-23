"""
IRBANK API 学習用スクリプト
----------------------------
API の基本（認証 → GET リクエスト → JSON 解析）を学びながら、
株価を取得して SMA（単純移動平均）を計算する。

■ 事前準備
    pip install requests pandas

    PowerShell で API キーをセット（IRBANK Connect で発行）:
        $env:IRBANK_API_KEY = "irbk_key_..."

■ 実行例
    python sma.py              # トヨタ(7203) の SMA25
    python sma.py 6758         # ソニーG
    python sma.py 7203 --period 5

■ ドキュメント
    https://docs.irbank.net/
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import date, timedelta

import pandas as pd
import requests

BASE_URL = "https://api.irbank.net/v1"


def get_api_key() -> str:
    """環境変数から API キーを読み込む。"""
    key = os.environ.get("IRBANK_API_KEY", "").strip()
    if not key:
        print("エラー: 環境変数 IRBANK_API_KEY が未設定です。")
        print('  PowerShell: $env:IRBANK_API_KEY = "irbk_key_..."')
        sys.exit(1)
    return key


def api_get(path: str, params: dict | None = None) -> dict:
    """
    IRBANK API への共通 GET リクエスト。

    API の基本パターン:
      1. URL を組み立てる
      2. Authorization ヘッダーに Bearer トークンを付ける
      3. GET でリクエストを送る
      4. ステータスコードを確認する
      5. JSON を dict に変換して返す
    """
    url = f"{BASE_URL}{path}"
    headers = {"Authorization": f"Bearer {get_api_key()}"}

    print(f"  GET {url}" + (f"  params={params}" if params else ""))
    response = requests.get(url, headers=headers, params=params, timeout=30)

    if response.status_code == 401:
        print("認証エラー (401): API キーを確認してください。")
        sys.exit(1)

    if not response.ok:
        try:
            body = response.json()
        except ValueError:
            body = response.text
        print(f"API エラー ({response.status_code}): {body}")
        sys.exit(1)

    return response.json()


def check_usage() -> None:
    """
    Step 1: 接続確認。
    GET /usage は日次リクエスト上限を消費しないので、最初のテストに最適。
    """
    print("\n=== Step 1: 接続確認 (GET /usage) ===")
    data = api_get("/usage")
    print(f"  残りリクエスト: {data}")


def fetch_security(code: str) -> dict:
    """Step 2: 銘柄詳細を取得（エンドポイントの練習用）。"""
    print(f"\n=== Step 2: 銘柄詳細 (GET /securities/{code}) ===")
    return api_get(f"/securities/{code}")


def fetch_all_prices(
    code: str,
    *,
    from_date: str | None = None,
    to_date: str | None = None,
) -> list[dict]:
    """
    Step 3: 日次株価を取得（ページネーション対応）。

    レスポンスの prices は新しい順。next_cursor が null になるまで繰り返す。
    """
    print(f"\n=== Step 3: 株価取得 (GET /securities/{code}/prices) ===")
    params: dict[str, str | int] = {"limit": 500}
    if from_date:
        params["from"] = from_date
    if to_date:
        params["to"] = to_date

    all_prices: list[dict] = []
    cursor: str | None = None

    while True:
        page_params = dict(params)
        if cursor:
            page_params["cursor"] = cursor

        data = api_get(f"/securities/{code}/prices", page_params)
        batch = data.get("prices", [])
        all_prices.extend(batch)

        if data.get("reason") and not batch:
            print(f"  データなし: {data['reason']}")
            break

        cursor = data.get("next_cursor")
        print(f"  取得: {len(batch)} 件（累計 {len(all_prices)} 件）")
        if not cursor:
            break

    return all_prices


def prices_to_dataframe(prices: list[dict]) -> pd.DataFrame:
    """API の JSON 配列を pandas DataFrame に変換（日付昇順）。"""
    if not prices:
        return pd.DataFrame()

    df = pd.DataFrame(prices)
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").set_index("date")
    return df


def calc_sma(df: pd.DataFrame, period: int, column: str = "adj_close") -> pd.Series:
    """
    SMA（Simple Moving Average）を計算。

    API はテクニカル指標を返さないので、取得した終値から自前で計算する。
    時系列比較には adj_close（調整後終値）を使う（公式ドキュメント推奨）。
    """
    return df[column].rolling(window=period, min_periods=period).mean()


def print_sma_report(code: str, df: pd.DataFrame, period: int) -> None:
    """直近の SMA と現在値を表示。"""
    sma = calc_sma(df, period)
    latest = df.iloc[-1]
    latest_sma = sma.iloc[-1]

    if pd.isna(latest_sma):
        print(f"\nデータ不足: SMA{period} には {period} 日分以上の株価が必要です。")
        print(f"  現在 {len(df)} 日分")
        return

    close = latest["adj_close"]
    diff_pct = (close - latest_sma) / latest_sma * 100

    print(f"\n=== 結果: {code} SMA{period} ===")
    print(f"  日付:       {df.index[-1].date()}")
    print(f"  調整後終値: {close:,.1f} 円")
    print(f"  SMA{period}:    {latest_sma:,.1f} 円")
    print(f"  乖離率:     {diff_pct:+.2f}%")

    print(f"\n--- 直近5日 ---")
    tail = pd.DataFrame({
        "終値": df["adj_close"].tail(5),
        f"SMA{period}": sma.tail(5),
    })
    print(tail.to_string(float_format=lambda x: f"{x:,.1f}"))


def main() -> None:
    parser = argparse.ArgumentParser(description="IRBANK API で株価を取得し SMA を計算")
    parser.add_argument("code", nargs="?", default="7203", help="証券コード (例: 7203)")
    parser.add_argument("--period", type=int, default=25, help="SMA の期間 (デフォルト: 25)")
    parser.add_argument("--days", type=int, default=120, help="取得する日数 (デフォルト: 120)")
    parser.add_argument("--skip-intro", action="store_true", help="接続確認・銘柄詳細をスキップ")
    args = parser.parse_args()

    code = args.code.strip()

    if not args.skip_intro:
        check_usage()
        security = fetch_security(code)
        name = security.get("name") or security.get("company_name") or "（名称不明）"
        print(f"  銘柄名: {name}")

    to_date = date.today().isoformat()
    from_date = (date.today() - timedelta(days=args.days)).isoformat()
    prices = fetch_all_prices(code, from_date=from_date, to_date=to_date)

    df = prices_to_dataframe(prices)
    if df.empty:
        print("株価データが取得できませんでした。")
        sys.exit(1)

    print_sma_report(code, df, args.period)


if __name__ == "__main__":
    main()
