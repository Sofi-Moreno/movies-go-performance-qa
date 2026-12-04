import os
import json
import time
import shutil
import hashlib
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed

BASE_URL = os.getenv("BASE_URL", "http://localhost:8080")
JSON_DIR = os.getenv("MOVIES_JSON_DIR", "target-app/Back/src/main/java/com/backend/moviesgo/json")
MOVIES_JSON = os.path.join(JSON_DIR, "movies.json")
BUYERS_JSON = os.path.join(JSON_DIR, "buyers.json")
RESULTS_DIR = os.getenv("RESULTS_DIR", "qa-repo/results/graybox")


def sha256_file(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def extract_buyers_list(buyers_res: dict) -> list:
    raw_buyers = buyers_res.get("value", [])
    if isinstance(raw_buyers, dict) and "users" in raw_buyers:
        return raw_buyers["users"]
    return raw_buyers if isinstance(raw_buyers, list) else []


def test_cp_cg_01_concurrency_capacity() -> dict:
    """CP-CG-01 (Capacidad): Ráfaga paralela de 25 peticiones /rent e inspección de integridad JSON."""
    movie_id = "tt_cg_01"
    with open(MOVIES_JSON, "r", encoding="utf-8") as f:
        movies = json.load(f)

    movies = [m for m in movies if m.get("imdbID") != movie_id]
    movies.append({
        "imdbID": movie_id,
        "title": "GrayBox Concurrency Test",
        "genre": ["Action"],
        "reviews": [],
        "rating": "8.0",
        "released": "2025",
        "poster": "N/A",
        "plot": "Concurrency test",
        "price": "10",
        "stock": "25"
    })
    with open(MOVIES_JSON, "w", encoding="utf-8") as f:
        json.dump(movies, f, indent=2)

    # Crear 25 compradores con la película en su carrito
    buyer_ids = []
    for i in range(25):
        email = f"cg01_user_{i}@ucab.edu.ve"
        requests.post(f"{BASE_URL}/addBuyer", params={
            "name": f"User {i}", "email": email, "password": "123",
            "address": "Caracas", "phone": "04140000000"
        }, timeout=10)

    buyers_res = requests.get(f"{BASE_URL}/getBuyers", timeout=10).json()
    for b in extract_buyers_list(buyers_res):
        if b.get("email", "").startswith("cg01_user_"):
            bid = b["id"]
            buyer_ids.append(bid)
            requests.post(f"{BASE_URL}/addToCart", params={
                "buyerId": bid, "movieId": movie_id,
                "startDate": "2026-12-01", "endDate": "2026-12-03",
                "price": "10", "days": "2"
            }, timeout=10)

    # Disparo concurrente de 25 /rent simultáneos
    latencies_ms = []
    start_batch = time.perf_counter()
    with ThreadPoolExecutor(max_workers=25) as executor:
        futures = [
            executor.submit(requests.post, f"{BASE_URL}/rent", params={"id": bid}, timeout=20)
            for bid in buyer_ids
        ]
        for fut in as_completed(futures):
            t0 = time.perf_counter()
            r = fut.result()
            latencies_ms.append((time.perf_counter() - t0) * 1000)
    total_batch_ms = (time.perf_counter() - start_batch) * 1000

    # Auditoría interna directa en disco
    json_valid = True
    final_stock = None
    try:
        with open(MOVIES_JSON, "r", encoding="utf-8") as f:
            disk_movies = json.load(f)
        with open(BUYERS_JSON, "r", encoding="utf-8") as f:
            json.load(f)
        for m in disk_movies:
            if m.get("imdbID") == movie_id:
                final_stock = m.get("stock")
    except Exception:
        json_valid = False

    return {
        "id": "CP-CG-01",
        "subcharacteristic": "Capacidad",
        "concurrent_requests": len(buyer_ids),
        "total_batch_ms": round(total_batch_ms, 2),
        "json_integrity_valid": json_valid,
        "final_stock_in_disk": final_stock,
        "passed": json_valid and final_stock is not None
    }


def test_cp_cg_02_external_quota_and_disk_immutability() -> dict:
    """CP-CG-02 (Utilización de Recursos): 15 consultas repetidas y verificación SHA-256 en disco."""
    hash_movies_before = sha256_file(MOVIES_JSON)
    hash_buyers_before = sha256_file(BUYERS_JSON)

    latencies = []
    status_codes = []
    for _ in range(15):
        t0 = time.perf_counter()
        res = requests.get(f"{BASE_URL}/getMoviesAvailables", params={"s": "Batman"}, timeout=15)
        latencies.append((time.perf_counter() - t0) * 1000)
        status_codes.append(res.status_code)

    hash_movies_after = sha256_file(MOVIES_JSON)
    hash_buyers_after = sha256_file(BUYERS_JSON)

    immutable = (hash_movies_before == hash_movies_after) and (hash_buyers_before == hash_buyers_after)
    no_500 = all(code == 200 for code in status_codes)

    return {
        "id": "CP-CG-02",
        "subcharacteristic": "Utilización de Recursos",
        "repeated_external_calls": 15,
        "avg_latency_ms": round(sum(latencies) / len(latencies), 2),
        "disk_files_immutable": immutable,
        "passed": immutable and no_500
    }


def test_cp_cg_03_ram_vs_disk_temporal_latency() -> dict:
    """CP-CG-03 (Comportamiento Temporal): Compara /addToCart (RAM) vs /rent y /returnMovie (Doble JSON)."""
    movie_id = "tt_cg_03"
    with open(MOVIES_JSON, "r", encoding="utf-8") as f:
        movies = json.load(f)
    movies = [m for m in movies if m.get("imdbID") != movie_id]
    movies.append({
        "imdbID": movie_id, "title": "Temporal Disk Test", "genre": ["Drama"],
        "reviews": [], "rating": "7.5", "released": "2024", "poster": "N/A",
        "plot": "Latency test", "price": "12", "stock": "5"
    })
    with open(MOVIES_JSON, "w", encoding="utf-8") as f:
        json.dump(movies, f, indent=2)

    requests.post(f"{BASE_URL}/addBuyer", params={
        "name": "Temporal User", "email": "cg03@ucab.edu.ve", "password": "123",
        "address": "Caracas", "phone": "04141111111"
    }, timeout=10)
    buyers_res = requests.get(f"{BASE_URL}/getBuyers", timeout=10).json()
    bid = next(b["id"] for b in extract_buyers_list(buyers_res) if b["email"] == "cg03@ucab.edu.ve")

    t0 = time.perf_counter()
    requests.post(f"{BASE_URL}/addToCart", params={
        "buyerId": bid, "movieId": movie_id,
        "startDate": "2026-12-01", "endDate": "2026-12-02", "price": "12", "days": "1"
    }, timeout=10)
    add_cart_ms = (time.perf_counter() - t0) * 1000

    t1 = time.perf_counter()
    requests.post(f"{BASE_URL}/rent", params={"id": bid}, timeout=15)
    rent_ms = (time.perf_counter() - t1) * 1000

    t2 = time.perf_counter()
    requests.post(f"{BASE_URL}/returnMovie", params={"buyerId": bid, "movieId": movie_id}, timeout=15)
    return_ms = (time.perf_counter() - t2) * 1000

    with open(MOVIES_JSON, "r", encoding="utf-8") as f:
        restored_stock = next(m["stock"] for m in json.load(f) if m["imdbID"] == movie_id)

    return {
        "id": "CP-CG-03",
        "subcharacteristic": "Comportamiento Temporal",
        "addToCart_ram_ms": round(add_cart_ms, 2),
        "rent_disk_ms": round(rent_ms, 2),
        "returnMovie_disk_ms": round(return_ms, 2),
        "restored_stock": restored_stock,
        "passed": restored_stock == "5"
    }


def test_cp_cg_04_catalog_volume_scalability() -> dict:
    """CP-CG-04 (Capacidad): Crecimiento de movies.json a 300 registros y latencia de /getMovies."""
    with open(MOVIES_JSON, "r", encoding="utf-8") as f:
        movies = json.load(f)

    for i in range(300):
        movies.append({
            "imdbID": f"tt_vol_{i}", "title": f"Scale Movie {i}", "genre": ["Action", "Sci-Fi"],
            "reviews": [], "rating": "7.0", "released": "2023", "poster": "N/A",
            "plot": "Volume test payload", "price": "9", "stock": "10"
        })
    with open(MOVIES_JSON, "w", encoding="utf-8") as f:
        json.dump(movies, f, indent=2)

    size_kb = round(os.path.getsize(MOVIES_JSON) / 1024, 2)

    # Forzar recarga en memoria vía editMovieStockPrice y medir consulta
    requests.patch(f"{BASE_URL}/editMovieStockPrice", params={"id": "tt_vol_0", "stock": "10"}, timeout=10)
    t0 = time.perf_counter()
    res = requests.get(f"{BASE_URL}/getMovies", params={"s": "Scale", "g": "Action"}, timeout=10)
    query_ms = (time.perf_counter() - t0) * 1000

    return {
        "id": "CP-CG-04",
        "subcharacteristic": "Capacidad",
        "movies_json_size_kb": size_kb,
        "search_latency_ms": round(query_ms, 2),
        "http_status": res.status_code,
        "passed": res.status_code == 200 and query_ms < 500
    }


def main():
    os.makedirs(RESULTS_DIR, exist_ok=True)
    backup_movies = MOVIES_JSON + ".bak"
    backup_buyers = BUYERS_JSON + ".bak"
    shutil.copy2(MOVIES_JSON, backup_movies)
    shutil.copy2(BUYERS_JSON, backup_buyers)

    try:
        report = [
            test_cp_cg_01_concurrency_capacity(),
            test_cp_cg_02_external_quota_and_disk_immutability(),
            test_cp_cg_03_ram_vs_disk_temporal_latency(),
            test_cp_cg_04_catalog_volume_scalability()
        ]
    finally:
        shutil.move(backup_movies, MOVIES_JSON)
        shutil.move(backup_buyers, BUYERS_JSON)

    json_out = os.path.join(RESULTS_DIR, "graybox-report.json")
    with open(json_out, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    print("=== RESULTADOS AUDITORÍA CAJA GRIS (ISO/IEC 25010 - EFICIENCIA DE DESEMPEÑO) ===")
    for item in report:
        print(json.dumps(item, ensure_ascii=False))

    if not all(r["passed"] for r in report):
        raise SystemExit(1)


if __name__ == "__main__":
    main()