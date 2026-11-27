"""Decode a video on the host and run every preprocessed frame on V851S NPU."""
import csv
import json
import os
import subprocess
import shutil
import socket
import struct
import time
from pathlib import Path

import cv2
import numpy as np


VIDEO_PATH = Path(os.environ.get("PINET_VIDEO_PATH", "/home/lth/Desktop/LUMI/LUMI_Project/AI-ROBOT/AI_projects/Lane_Detection/video1.mp4"))
BOARD_HOST = os.environ.get("PINET_BOARD_HOST", "10.10.61.26")
BOARD_PORT = 8556
OUTPUT_DIR = Path(__file__).resolve().parent / "captures"
METRICS_DIR = Path(__file__).resolve().parents[2] / "NPUWork/PiNet_3H"
INPUT_W, INPUT_H = 512, 256
FRAME_BYTES = 3 * INPUT_W * INPUT_H


def receive_exact(connection, size):
    chunks = bytearray()
    while len(chunks) < size:
        block = connection.recv(size - len(chunks))
        if not block:
            raise ConnectionError("V851S disconnected during frame response")
        chunks.extend(block)
    return bytes(chunks)


def connect_board():
    deadline = time.monotonic() + 90
    last_error = None
    while time.monotonic() < deadline:
        try:
            connection = socket.create_connection((BOARD_HOST, BOARD_PORT), timeout=5)
            connection.settimeout(180)
            return connection
        except OSError as error:
            last_error = error
            time.sleep(1)
    raise TimeoutError(f"PiNet server did not start on V851S: {last_error}")


def to_model_input(frame):
    height, width = frame.shape[:2]
    bottom_half = frame[height // 2:, :, :]
    resized = cv2.resize(bottom_half, (INPUT_W, INPUT_H), interpolation=cv2.INTER_LINEAR)
    nchw = np.ascontiguousarray(resized.transpose(2, 0, 1))
    return nchw.tobytes()


def draw_lanes(frame, lanes):
    height, width = frame.shape[:2]
    for lane in lanes:
        points = []
        for x, y in lane:
            px = round(x * width / INPUT_W)
            py = round(height / 2 + y * (height / 2) / INPUT_H)
            points.append((px, py))
        if len(points) > 1:
            cv2.polylines(frame, [np.asarray(points, dtype=np.int32)], False, (0, 255, 0), 4, cv2.LINE_AA)
    return frame


def main():
    if not VIDEO_PATH.is_file():
        raise FileNotFoundError(VIDEO_PATH)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    METRICS_DIR.mkdir(parents=True, exist_ok=True)
    capture = cv2.VideoCapture(str(VIDEO_PATH))
    if not capture.isOpened():
        raise RuntimeError(f"Could not decode video: {VIDEO_PATH}")
    source_fps = capture.get(cv2.CAP_PROP_FPS) or 25.0
    expected_frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    annotated_path = OUTPUT_DIR / "video1_pinet_annotated.mp4"
    metrics_path = METRICS_DIR / "video1_board_frames.csv"
    summary_path = METRICS_DIR / "video1_board_summary.json"

    completed_before = 0
    if metrics_path.exists():
        with metrics_path.open(newline="", encoding="utf-8") as existing:
            completed_before = sum(1 for _ in csv.DictReader(existing))
    if completed_before >= expected_frames:
        raise RuntimeError(f"Metrics already contain {completed_before} frames; remove them before a fresh run")
    if completed_before:
        capture.set(cv2.CAP_PROP_POS_FRAMES, completed_before)
        annotated_path = OUTPUT_DIR / "video1_pinet_annotated_tail.mp4"
        metrics_mode = "a"
        print(f"[INFO] Resuming after {completed_before} recorded frames", flush=True)
    else:
        metrics_mode = "w"

    connection = connect_board()
    writer = None
    prep_times, send_times, infer_times, npu_times, post_times, lane_counts = [], [], [], [], [], []
    frame_count = 0
    wall_start = time.monotonic()
    with metrics_path.open(metrics_mode, newline="", encoding="utf-8") as metrics_file:
        rows = csv.writer(metrics_file)
        if not completed_before:
            rows.writerow(("frame", "lane_count", "board_infer_ms", "npu_run_ms", "board_postprocess_ms", "host_preprocess_ms", "transfer_roundtrip_ms"))
        try:
            while True:
                decoded, frame = capture.read()
                if not decoded:
                    break
                started = time.perf_counter()
                payload = to_model_input(frame)
                prep_ms = (time.perf_counter() - started) * 1000
                if len(payload) != FRAME_BYTES:
                    raise RuntimeError(f"Unexpected model input size: {len(payload)}")

                transfer_start = time.perf_counter()
                for attempt in range(5):
                    try:
                        connection.sendall(payload)
                        result, lane_count, infer_us, run_us, post_us = struct.unpack("!5I", receive_exact(connection, 20))
                        break
                    except (OSError, ConnectionError, TimeoutError):
                        connection.close()
                        if attempt == 4:
                            raise
                        print(f"[WARNING] Wi-Fi transfer stalled at frame {completed_before + frame_count}; reconnecting ({attempt + 1}/4)", flush=True)
                        connection = connect_board()
                if result:
                    raise RuntimeError(f"V851S PiNet NPU failed on frame {frame_count}")
                lanes = []
                for _ in range(lane_count):
                    (point_count,) = struct.unpack("!I", receive_exact(connection, 4))
                    raw_points = receive_exact(connection, point_count * 8)
                    values = struct.unpack(f"!{point_count * 2}I", raw_points) if point_count else ()
                    lanes.append(list(zip(values[0::2], values[1::2])))
                transfer_roundtrip_ms = (time.perf_counter() - transfer_start) * 1000

                if writer is None:
                    height, width = frame.shape[:2]
                    writer = cv2.VideoWriter(str(annotated_path), cv2.VideoWriter_fourcc(*"mp4v"),
                                             source_fps, (width, height))
                    if not writer.isOpened():
                        raise RuntimeError(f"Could not create annotated video: {annotated_path}")
                writer.write(draw_lanes(frame, lanes))
                infer_ms, npu_ms, post_ms = infer_us / 1000, run_us / 1000, post_us / 1000
                absolute_frame = completed_before + frame_count
                rows.writerow((absolute_frame, lane_count, f"{infer_ms:.3f}", f"{npu_ms:.3f}", f"{post_ms:.3f}",
                               f"{prep_ms:.3f}", f"{transfer_roundtrip_ms:.3f}"))
                metrics_file.flush()
                prep_times.append(prep_ms)
                send_times.append(transfer_roundtrip_ms)
                infer_times.append(infer_ms)
                npu_times.append(npu_ms)
                post_times.append(post_ms)
                lane_counts.append(lane_count)
                frame_count += 1
                if frame_count % 100 == 0:
                    print(f"[INFO] Board PiNet processed {completed_before + frame_count}/{expected_frames} frames", flush=True)
        finally:
            connection.close()
            capture.release()
            if writer is not None:
                writer.release()

    elapsed = time.monotonic() - wall_start

    all_metrics = list(csv.DictReader(metrics_path.open(newline="", encoding="utf-8")))

    def column(name):
        return [float(row[name]) for row in all_metrics]

    def stats(values):
        array = np.asarray(values, dtype=np.float64)
        return {"mean": round(float(array.mean()), 3), "p50": round(float(np.percentile(array, 50)), 3),
                "p95": round(float(np.percentile(array, 95)), 3)}

    summary = {
        "video": str(VIDEO_PATH), "video_fps": source_fps, "expected_frames": expected_frames,
        "processed_frames": len(all_metrics), "elapsed_s_current_session": round(elapsed, 3),
        "effective_streamed_video_fps_current_session": round(frame_count / elapsed, 3) if elapsed else 0,
        "lane_frames": sum(int(row["lane_count"]) > 0 for row in all_metrics),
        "mean_lanes_per_frame": round(float(np.mean(column("lane_count"))), 3) if all_metrics else 0,
        "host_preprocess_ms": stats(column("host_preprocess_ms")),
        "send_infer_receive_ms": stats(column("transfer_roundtrip_ms")),
        "board_infer_ms": stats(column("board_infer_ms")),
        "board_npu_run_ms": stats(column("npu_run_ms")),
        "board_postprocess_ms": stats(column("board_postprocess_ms")),
        "annotated_video": str(annotated_path), "frame_metrics_csv": str(metrics_path),
        "scope": "Video decoded/preprocessed on host; NBG inference and lane clustering run on V851S VIPLite/NPU.",
    }
    if completed_before:
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg:
            concat_list = OUTPUT_DIR / "video1_pinet_concat.txt"
            complete_path = OUTPUT_DIR / "video1_pinet_annotated_complete.mp4"
            concat_list.write_text("file 'video1_pinet_annotated.mp4'\nfile 'video1_pinet_annotated_tail.mp4'\n", encoding="utf-8")
            subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
                            "-i", str(concat_list), "-c", "copy", "-y", str(complete_path)], check=True)
            os.replace(complete_path, OUTPUT_DIR / "video1_pinet_annotated.mp4")
            concat_list.unlink(missing_ok=True)
            (OUTPUT_DIR / "video1_pinet_annotated_tail.mp4").unlink(missing_ok=True)
            summary["annotated_video"] = str(OUTPUT_DIR / "video1_pinet_annotated.mp4")
        else:
            summary["annotated_video"] = None
            summary["annotated_video_parts"] = [str(OUTPUT_DIR / "video1_pinet_annotated.mp4"), str(OUTPUT_DIR / "video1_pinet_annotated_tail.mp4")]
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
