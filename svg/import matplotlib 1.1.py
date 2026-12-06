import matplotlib.pyplot as plt


def setup_grid(title, xmin, xmax, ymin, ymax):
    plt.figure(figsize=(7, 7))
    plt.xlim(xmin, xmax)
    plt.ylim(ymin, ymax)
    plt.xticks(range(xmin, xmax + 1))
    plt.yticks(range(ymin, ymax + 1))
    plt.grid(True, which="both", linestyle="--", alpha=0.5)
    plt.gca().set_aspect("equal", adjustable="box")
    plt.title(title)
    plt.xlabel("X")
    plt.ylabel("Y")



points = []

print("Enter the coordinates of five points.")
print("Coordinates must be integers.")

for i in range(5):
    x = int(input(f"Enter X coordinate for point P{i + 1}: "))
    y = int(input(f"Enter Y coordinate for point P{i + 1}: "))
    points.append((x, y))



x_values = [point[0] for point in points]
y_values = [point[1] for point in points]

xmin = min(x_values) - 2
xmax = max(x_values) + 2
ymin = min(y_values) - 2
ymax = max(y_values) + 2



setup_grid("Five User-Specified Labeled Points",
           xmin, xmax, ymin, ymax)



for i, (x, y) in enumerate(points):
    plt.plot(x, y, marker="o", color="blue")
    plt.text(x + 0.15, y + 0.15, f"P{i + 1}", fontsize=12)



plt.show()