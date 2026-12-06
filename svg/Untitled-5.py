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


x1, y1 = DDA(2, 2, 5, 10)


x2, y2 = DDA(8, 7, 2, 3)

print("Steep Line Points:", list(zip(x1, y1)))
print("Negative Line Points:", list(zip(x2, y2)))
plt.figure(figsize=(8, 6))


plt.plot(x1, y1, "ro-", label="Steep Line: (2,2) to (5,10)")


plt.plot(x2, y2, "bo-", label="Negative Slope: (8,7) to (2,3)")

plt.grid(True)
plt.xlabel("X")
plt.ylabel("Y")
plt.title("Exercise 2: DDA")
plt.legend()
plt.show()