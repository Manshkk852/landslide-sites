"""
overture_roads.py
Road lines of Tajikistan and its borders from the Overture Maps transportation theme (OpenStreetMap data, ODbL),
used only to measure how far each calibration sample lies from a road.

Author: Oliver Fletcher-Burgess

Usage: python overture_roads.py --release 2026-12-16.0 --out roads.parquet
"""
import argparse
import os
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.fs as pf
import pyarrow.parquet as pq

BOX = (67.2, 36.6, 75.3, 41.1)
MOTOR = ("motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential", "living_street", "service",
         "track", "unknown")


def filesystem():
    kw = {}
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    if proxy:
        p = urllib.parse.urlparse(proxy)
        kw["proxy_options"] = {"scheme": p.scheme, "host": p.hostname, "port": p.port}
        if os.environ.get("SSL_CERT_FILE"):
            kw["tls_ca_file_path"] = os.environ["SSL_CERT_FILE"]
    return pf.S3FileSystem(anonymous=True, region="us-west-2", **kw)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--release", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    fs = filesystem()
    base = f"overturemaps-us-west-2/release/{a.release}/theme=transportation/type=segment/"
    w, s, e, n = BOX

    def read(path):
        q = pq.ParquetFile(path, filesystem=fs)
        m = q.metadata
        names = [m.row_group(0).column(i).path_in_schema for i in range(m.num_columns)]
        ix = {k: names.index("bbox." + k) for k in ("xmin", "xmax", "ymin", "ymax")}
        out = []
        for g in range(m.num_row_groups):
            st = {k: m.row_group(g).column(i).statistics for k, i in ix.items()}
            if st["xmin"].min < e and st["xmax"].max > w and st["ymin"].min < n and st["ymax"].max > s:
                t = q.read_row_group(g, columns=["class", "bbox", "geometry"]).flatten()
                k = pc.and_(pc.and_(pc.less(t["bbox.xmin"], e), pc.greater(t["bbox.xmax"], w)),
                            pc.and_(pc.less(t["bbox.ymin"], n), pc.greater(t["bbox.ymax"], s)))
                t = t.filter(pc.and_(k, pc.is_in(t["class"], pa.array(MOTOR))))
                if len(t):
                    out.append(t.select(["class", "geometry"]))
        return out
    files = [f.path for f in fs.get_file_info(pf.FileSelector(base)) if f.size]
    with ThreadPoolExecutor(8) as ex:
        parts = [t for r in ex.map(read, files) for t in r]
    t = pa.concat_tables(parts, promote_options="permissive")
    pq.write_table(t, a.out)
    print(f"{len(t)} road lines")


if __name__ == "__main__":
    main()
