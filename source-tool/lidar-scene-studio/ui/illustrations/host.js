/* Chỗ gắn hình Hairline vào app: file hình gọi hairline({...}) để đăng ký, host gắn nó vào mọi phần tử
   [data-illustration="<tên>"]. Màu nét lấy từ token Hallmark qua --hairline-* (khai báo ở tokens.css), không có màu riêng.
   Giống bench.html của skill: tạo khung, svg 400 × 320, gọi mount(..., giá trị giữa của range). Chạy sau hairline-kernel.js. */
(() => {
  const figs = {};
  function mount(host) {
    const f = figs[host.dataset.illustration];
    if (!f || host.dataset.mounted) return;
    host.dataset.mounted = "1";
    HL.inject(document);
    const stage = document.createElement("div");
    stage.setAttribute("data-hairline", f.name); stage.setAttribute("role", "img"); stage.setAttribute("aria-label", f.means);
    host.append(stage);
    const svg = HL.mk("svg", { viewBox: "0 0 400 320", "aria-hidden": "true" }, stage);
    f.mount({ stage, svg, read: { textContent: "" } }, f.range[1]);
  }
  window.hairline = (f) => { figs[f.name] = f; document.querySelectorAll(`[data-illustration="${f.name}"]`).forEach(mount); };
})();
