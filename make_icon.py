import math, os
from PIL import Image, ImageDraw, ImageFont

S = 256
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

# 圆角深蓝底
d.rounded_rectangle([8, 8, S - 8, S - 8], radius=46, fill=(23, 54, 93, 255))
d.rounded_rectangle([8, 8, S - 8, S - 8], radius=46, outline=(46, 117, 182, 255), width=4)

# 扩增曲线（S 形）
pts = []
for i in range(101):
    x = 34 + i * 1.88
    t = i / 100 * 10 - 4.4
    y = 208 - 62 / (1 + math.exp(-1.6 * t))
    pts.append((x, y))
d.line(pts, fill=(120, 200, 255, 255), width=7, joint="curve")

# 基线
d.line([(34, 200), (222, 200)], fill=(90, 120, 150, 255), width=3)

# 小溶解峰（左侧上方）
peak = []
for i in range(50):
    x = 40 + i * 1.55
    y = 128 - 30 * math.exp(-((i - 25) ** 2) / 55.0)
    peak.append((x, y))
d.line(peak, fill=(237, 125, 49, 255), width=5, joint="curve")

# 文字 qPCR
try:
    font = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 60)
except Exception:
    font = ImageFont.load_default()
d.text((S // 2, 48), "qPCR", font=font, fill=(255, 255, 255, 255), anchor="mm")

out = os.path.join(os.path.dirname(__file__), "icon.ico")
img.save(out, sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
img.save(os.path.join(os.path.dirname(__file__), "icon.png"))
print("icon saved", out)
