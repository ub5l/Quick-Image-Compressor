import matplotlib.pyplot as plt


def DDA_with_count(x1, y1, x2, y2):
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

 
  pixel_count = len(x_pixels)

  return x_pixels, y_pixels, steps, pixel_count



x_pts, y_pts, steps, count = DDA_with_count(1, 1, 9, 5)


print(f"dx = {9-1}, dy = {5-1}")
print(f"Steps = {steps}")
print(f"Number of generated pixels = {count}")
print("Generated Pixels:", list(zip(x_pts, y_pts)))
plt.figure(figsize=(6, 4))
plt.plot(x_pts, y_pts, "ro-", label=f"Pixels Count = {count}")
plt.grid(True)
plt.xlabel("X")
plt.ylabel("Y")
plt.title("Exercise 3: Count the number")
plt.legend()
plt.show()