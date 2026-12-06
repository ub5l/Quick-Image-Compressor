import matplotlib.pyplot as plt


def DDA(x1, y1, x2, y2):
  dx = x2 - x1
  dy = y2 - y1

  steps = max(abs(dx), abs(dy))

  x_inc = dx / steps
  y_inc = dy / steps

  x = x1
  y = y1

  x_pixels = []
  y_pixels = []

  for _ in range(steps + 1):
    x_pixels.append(round(x))
    y_pixels.append(round(y))
    x += x_inc
    y += y_inc

  return x_pixels, y_pixels



x_pts, y_pts = DDA(1, 1, 9, 5)
print("Points:", list(zip(x_pts, y_pts)))


plt.plot(x_pts, y_pts, "ro-")
plt.grid(True)
plt.title("Exercise 1: (1,1) to (9,5)")
plt.show()