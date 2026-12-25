document.addEventListener("DOMContentLoaded", async () => {
  const canvas = document.getElementById("priceHistoryChart");
  if (!canvas) return;

  const productId = canvas.dataset.productId;
  try {
    const response = await fetch(`/api/products/${productId}/history`);
    const data = await response.json();
    if (!response.ok) return;

    new Chart(canvas, {
      type: "line",
      data: {
        labels: data.labels,
        datasets: [
          {
            label: "Giá sản phẩm (VNĐ)",
            data: data.prices,
            borderColor: "#059669",
            backgroundColor: "rgba(5, 150, 105, 0.12)",
            borderWidth: 2.5,
            pointRadius: 4,
            pointBackgroundColor: "#059669",
            pointHoverRadius: 6,
            fill: true,
            tension: 0.25,
          },
        ],
      },
      options: {
        responsive: true,
        plugins: {
          tooltip: {
            callbacks: {
              label: (ctx) => {
                const price = Number(ctx.raw).toLocaleString("vi-VN") + "₫";
                const note = data.notes[ctx.dataIndex] ? ` (${data.notes[ctx.dataIndex]})` : "";
                return `${price}${note}`;
              },
            },
          },
        },
        scales: {
          y: {
            ticks: {
              callback: (value) => Number(value).toLocaleString("vi-VN") + "₫",
            },
          },
        },
      },
    });
  } catch (err) {
    console.error("Không thể tải dữ liệu biểu đồ:", err);
  }
});
