import socket
import struct
import threading
import sys
import tkinter as tk
from tkinter import simpledialog, messagebox
import av
import pygame
import pyaudio

VIDEO_PORT = 27183
AUDIO_PORT = 27184

def recv_exact(sock, size):
    buf = bytearray()
    while len(buf) < size:
        chunk = sock.recv(size - len(buf))
        if not chunk:
            raise ConnectionError("انقطع الاتصال")
        buf.extend(chunk)
    return bytes(buf)

def audio_thread(host):
    try:
        p = pyaudio.PyAudio()
        stream = p.open(
            format=pyaudio.paInt16,
            channels=2,
            rate=48000,
            output=True,
            frames_per_buffer=1024
        )
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.connect((host, AUDIO_PORT))
        while True:
            data = sock.recv(4096)
            if not data:
                break
            stream.write(data)
    except Exception:
        pass

def ask_connection_mode():
    root = tk.Tk()
    root.withdraw()
    ip = simpledialog.askstring(
        "Marghich Cast - PC Receiver",
        "أدخل عنوان IP للهاتف (أو اتركه 127.0.0.1 للاتصال السلكي USB عبر ADB):",
        initialvalue="127.0.0.1"
    )
    root.destroy()
    return ip.strip() if ip else None

def main():
    host = sys.argv[1] if len(sys.argv) > 1 else ask_connection_mode()
    if not host:
        return

    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.settimeout(5.0)
        sock.connect((host, VIDEO_PORT))
        sock.settimeout(None)
    except Exception as e:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("خطأ في الاتصال", f"تعذر الاتصال بـ {host}:{VIDEO_PORT}\nتأكد من تشغيل البث على الهاتف.\n\n{e}")
        return

    header = recv_exact(sock, 8)
    phone_w, phone_h = struct.unpack(">II", header)

    threading.Thread(target=audio_thread, args=(host,), daemon=True).start()

    pygame.init()
    win_h = 860
    win_w = int(win_h * (phone_w / phone_h))
    screen = pygame.display.set_mode((win_w, win_h), pygame.RESIZABLE)
    pygame.display.set_caption(f"Marghich Cast ({host})")

    codec = av.CodecContext.create("h264", "r")
    codec.flags |= av.codec.context.Flags.LOW_DELAY

    send_lock = threading.Lock()
    def send_cmd(cmd):
        try:
            with send_lock:
                sock.sendall((cmd + "\n").encode("utf-8"))
        except Exception:
            pass

    latest_surface = [None]
    surface_lock = threading.Lock()
    running = [True]

    def video_receiver():
        try:
            while running[0]:
                size_data = recv_exact(sock, 4)
                frame_size = struct.unpack(">I", size_data)[0]
                if frame_size <= 0 or frame_size > 10_000_000:
                    continue
                nal_data = recv_exact(sock, frame_size)
                packet = av.Packet(nal_data)
                for frame in codec.decode(packet):
                    img = frame.to_ndarray(format="rgb24")
                    surf = pygame.image.frombuffer(img.tobytes(), (frame.width, frame.height), "RGB")
                    with surface_lock:
                        latest_surface[0] = surf
        except Exception:
            running[0] = False

    threading.Thread(target=video_receiver, daemon=True).start()

    mouse_down_pos = None
    clock = pygame.time.Clock()

    while running[0]:
        cur_w, cur_h = screen.get_size()
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running[0] = False
            elif event.type == pygame.MOUSEBUTTONDOWN:
                if event.button == 1:
                    mouse_down_pos = event.pos
                elif event.button == 3:
                    send_cmd("KEY|BACK")
                elif event.button == 2:
                    send_cmd("KEY|HOME")
            elif event.type == pygame.MOUSEBUTTONUP and event.button == 1 and mouse_down_pos:
                x1, y1 = mouse_down_pos[0] / cur_w, mouse_down_pos[1] / cur_h
                x2, y2 = event.pos[0] / cur_w, event.pos[1] / cur_h
                dist = ((event.pos[0] - mouse_down_pos[0])**2 + (event.pos[1] - mouse_down_pos[1])**2)**0.5
                if dist < 12:
                    send_cmd(f"TAP|{x2:.4f}|{y2:.4f}")
                else:
                    send_cmd(f"SWIPE|{x1:.4f}|{y1:.4f}|{x2:.4f}|{y2:.4f}")
                mouse_down_pos = None
            elif event.type == pygame.MOUSEWHEEL:
                if event.y > 0:
                    send_cmd("SWIPE|0.5|0.35|0.5|0.70")
                elif event.y < 0:
                    send_cmd("SWIPE|0.5|0.70|0.5|0.35")
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    send_cmd("KEY|BACK")
                elif event.key == pygame.K_HOME:
                    send_cmd("KEY|HOME")
                elif event.key == pygame.K_TAB and (event.mod & pygame.KMOD_ALT):
                    send_cmd("KEY|RECENTS")
                elif event.unicode and event.unicode.isprintable():
                    send_cmd(f"TEXT|{event.unicode}")

        with surface_lock:
            surf = latest_surface[0]
        if surf is not None:
            scaled = pygame.transform.smoothscale(surf, (cur_w, cur_h))
            screen.blit(scaled, (0, 0))
            pygame.display.flip()

        clock.tick(120)

    sock.close()
    pygame.quit()

if __name__ == "__main__":
    main()
