// Tải bản cài: file 80 MB vượt giới hạn 25 MiB mỗi file tĩnh, nên chia 4 phần trong dl/ (split -b 20m -d -a 1) rồi ghép lại khi tải
const NAME = "LiDAR-Scene-Studio-0.8.8-setup.exe", SIZE = 79973385, PARTS = 4;

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    if (url.pathname !== `/download/${NAME}`) return env.ASSETS.fetch(req);
    const { readable, writable } = new FixedLengthStream(SIZE);
    (async () => {
      for (let i = 0; i < PARTS; i++) {
        const r = await env.ASSETS.fetch(new URL(`/dl/${NAME}.${i}`, url));
        await r.body.pipeTo(writable, { preventClose: i < PARTS - 1 });
      }
    })();
    return new Response(readable, { headers: { "content-type": "application/octet-stream", "content-disposition": `attachment; filename="${NAME}"` } });
  },
};
