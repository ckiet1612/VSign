# AWS GPU nhan dang du phong

AWS chi chay inference; thu tu tren web la Modal > AWS > Mac.
Login, database, cap token va ghep cau van o Mac. Khong sao chep database,
nguoi dung, khoa SSH hay du lieu thu mau sang AWS.

## Trang thai ngay 03/11/2026

- Instance nguoi dung tao: Ubuntu 24.04, g6e.2xlarge, Seoul (`ap-northeast-2`).
- IP hien tai: `54.117.34.44`. Khong tao them instance, Elastic IP hay load balancer.
- Driver `580.178.04`; `nvidia-smi` xac nhan NVIDIA L40S, `46068 MiB`.
- Python `3.11.14`, PyTorch `2.0.0+cu118`, torchvision `0.15.1+cu118`, CUDA FP16.
- Service `vsign-inference` duoc enable khi boot, chay bang user rieng `vsign`.
- Uvicorn chi bind `127.0.0.1:8000`; Caddy la cong HTTPS/WSS duy nhat.
- Model: `sales30-mvitv2s-personal-v3-bodycrop-curated-head-epoch36`,
  `trim-bodycrop-v1`, 31 nhan. Check gate, label map va SHA256 truoc khi deploy.
- SHA256 checkpoint: `f127fd02732c810d9ac138b9f1ef53ae28794352e655d5975d79503427d4d217`.
- Health va metadata qua SSH da tra dung backend/model/GPU, khong phai mock.
- WebSocket thieu token, token gia va Origin khong duoc phep deu bi tu choi 403.
  Cac route auth/workspace/collection tren AWS tra 404.
- Sau khi nguoi dung mo inbound 80/443, da restart rieng Caddy de thu cap
  chung chi ngay thay vi cho retry. Inference service khong bi restart.
- HTTPS/WSS cong khai da duoc xac nhan; chung chi Let's Encrypt, het han
  `2027-02-01 10:06:13 UTC`, TLS duoc verify binh thuong, khong bo qua chung chi.
- Metadata AWS khop runtime Mac local. Ban dau API Mac production tra loi
  Cloudflare 530 (`1033`); sau yeu cau sua web ngay 03/11, da khoi phuc dung
  tunnel VSign bang LaunchAgent `vn.vsign.tunnel` dung HTTP/2 va edge IP auto.
  API health cong khai tra 200, metadata production khop AWS, CORS va WSS token
  passed. Chi tiet van hanh va gioi han service cu: `docs/PUBLIC_LOGIN.md`, muc 6.
  Chua test login bang tai khoan that/camera trong browser end-to-end.
- CORS cho Origin `https://vsign.io.vn` passed. WSS token hop le duoc chap nhan;
  thieu token, token gia, het han, sai workspace va sai Origin deu tra 403.
- Da bat hai bien AWS trong `apps/web/.env.development.local` (gitignored)
  va `apps/web/.env.production`. Da deploy frontend len `https://vsign.io.vn`
  qua GitHub main -> Vercel, commit `d0ec455`; Vercel bao success ngay 03/11/2026.
  Bundle production `/assets/index-DY1Gkwh4.js` khop byte voi build da kiem thu,
  co cau hinh AWS va nhanh nhan `AWS L40S` o statusbar goc duoi ben phai.
  Nhan phan anh socket dang phuc vu, khong phai chi endpoint duoc cau hinh;
  neu Modal dang phuc vu thi van hien Modal, khong ep chuyen sang AWS.

## Mo endpoint cong khai

Trong Security Group cua dung instance, them inbound TCP 80 va TCP 443 tu
`0.0.0.0/0`. Giu SSH 22 gioi han theo IP quan tri; khong mo 8000.
Khong dung HTTP/WS khong ma hoa tu website HTTPS, khong bo qua TLS.
Security Group da doc tu metadata instance: `launch-wizard-3`,
`sg-0371a32690376d19e`; instance `i-038cab2cf3dd80487`.

Hostname tam da cau hinh trong Caddy:
`gpu-vsign.54-117-34-44.sslip.io`. DNS phu thuoc sslip.io va IP hien tai;
day khong phai domain do du an so huu. Sau khi stop/start, IP co the doi;
kiem tra IP/DNS/chung chi, khong gia dinh hostname cu con tro dung may.
Nen chuyen sang subdomain cua du an khi co quyen quan ly DNS.

Moi lan doi IP/hostname, kiem tra HTTPS health/metadata va WebSocket co token voi
clip 16 frame, ca tu choi token sai va Origin sai. Chi sau do dat ca hai bien:

```dotenv
VITE_INFERENCE_AWS_HTTP_URL=https://gpu-vsign.54-117-34-44.sslip.io
VITE_INFERENCE_AWS_WS_URL=wss://gpu-vsign.54-117-34-44.sslip.io/ws/inference
```

Vite doc bien khi khoi dong/build; production can build/deploy lai. Khong tu
doi cac bien platform/Mac hoac hai bien Modal. Khong dat HMAC secret trong
bat ky bien `VITE_*` nao.

## Hanh vi frontend

- Probe metadata Modal va AWS doc lap: AWS co the phuc vu khi Modal cold-start.
- Chi chon GPU khi model, protocol, framing, kich thuoc/so frame va nhan khop Mac.
- Socket GPU khong mo duoc hoac mat ket noi qua grace 6 giay thi thu runtime ke tiep.
  Van nhan biet loi khi socket Mac cu dang duoc giu trong luc chuyen runtime.
- Modal hoi phuc duoc uu tien lai. Khong chuyen khi luot nhan dang dang cho ket qua.
  Kiem tra busy ca tai thoi diem socket moi mo: socket cu tiep tuc gui/nhan den
  khi het luot cho, khong chi kiem tra khi chon endpoint. Loi socket moi khong
  dong socket cu neu van dang cho ket qua.
- Probe moi 15 giay khi co hoat dong. Het hoat dong 10 phut thi dong socket GPU.
  Dong socket KHONG stop EC2; instance van phat sinh phi den khi nguoi dung stop.
- Token 10 phut, renew truoc khi het han 5 phut. Secret dung chung voi Mac/Modal,
  luu trong `/etc/vsign/inference-token-secret`, root:vsign 0640, khong in ra log.
- Sau renew, chi dung socket co dung URL/token moi de xac nhan ket noi thanh cong;
  socket cu dang connected khong che loi socket moi. Metadata duoc cap nhat sau
  moi probe thanh cong, ke ca khi tai su dung token chua den han renew.

## Kiem chung code ngay 03/11/2026

- Frontend: 93 file, 816 test passed, gom regression cho ba loi review:
  mat reply khi chuyen AWS sang Modal, socket token moi treo, metadata cache cu.
- Sau khi bat hai bien AWS: 42 test focused passed (config, endpoint, socket,
  backend badge). Truoc deploy da chay lai 93 file/816 test, lint, TypeScript
  va build day du trong ban sao source voi dependency cai moi ngoai iCloud;
  12 file frontend duoc commit khop ban sao da kiem thu.
- `npm run build` va `npm run lint` passed. Build van canh bao chunk lon hon 500 kB.
- Sau deploy: homepage, route `/workspace/recognize`, logo, manifest video mau
  va video landing deu tra 200. SHA256 bundle production:
  `297ba945bea0ac1028b1e7d0da212bbf7771cc57638673bd190c264c68c8d70d`.
- Playwright render component badge that voi CSS production o 320/390/1440 px:
  nhan `AWS L40S` nam trong viewport, khong tran chu; state Modal va connecting
  passed. Day la kiem tra component tach biet, khong phai login/camera that.
- WSS AWS duoc kiem tra lai voi Origin `https://vsign.io.vn`: token smoke
  ky local, han 60 giay, nhan `runtime_info` NVIDIA L40S va application reply;
  WSS khong token tra 403. Khong in hay luu token vao evidence.
- Python targeted: 29 test passed cho bundle deploy, token va PyTorch backend.
- `bash -n deploy/aws/install_runtime.sh` va `git diff --check` passed.
- Kiem tra lai tren EC2: inference va Caddy deu active, inference health OK.
- Tunnel SSH replay da dong; dev server van o `http://127.0.0.1:5174/`.
- Public TLS/WSS, replay va deploy frontend da duoc xac nhan. Chua kiem thu
  camera thiet bi that, capacity, login bang tai khoan that hay luot fallback
  AWS trong phien browser production da dang nhap.

## Tai trien khai

File key tren may Mac do nguoi dung quan ly, khong nam trong repository.
Khong tao moi hay xoay secret khi deploy AWS. Source co the co thay doi chua commit;
phai xem diff truoc khi dong goi, giu nguyen thay doi khong lien quan cua nguoi dung.

```bash
python3 scripts/prepare_aws_runtime.py \
  --output output/aws-stage \
  --hostname gpu-vsign.54-117-34-44.sslip.io
COPYFILE_DISABLE=1 tar --no-xattrs --exclude=__pycache__ --exclude='.DS_Store' \
  --exclude='._*' -czf output/aws-stage/runtime.tar.gz \
  services/inference/app services/inference/requirements.txt contracts deploy/aws \
  scripts/prepare_aws_runtime.py
```

Upload qua SSH vao thu muc staging 0700 cua user Ubuntu: runtime.tar.gz,
inference.env, inference-token-secret, caddy.env, install_runtime.sh va dung bon
file model `best.pt`, `labels.json`, `calibration.json`, `summary.json`.
Khong upload toan bo thu muc data hoac artifact. Sau do chay:

```bash
sudo bash /home/ubuntu/vsign-stage/install_runtime.sh /home/ubuntu/vsign-stage
```

Installer can driver NVIDIA, `python3-venv` va Caddy da cai. Lan dau tren Ubuntu nay:

```bash
sudo apt-get update
sudo apt-get install -y --no-install-recommends \
  linux-modules-nvidia-580-server-open-aws nvidia-utils-580-server \
  libnvidia-compute-580-server python3-venv caddy
sudo modprobe nvidia
```

Khong ap dung nguyen version/kernel nay cho AMI khac neu chua doi chieu apt.
Sau deploy, xoa ban secret staging o ca Mac va Ubuntu khi khong can nua.
Dung `systemctl status vsign-inference` va `journalctl -u vsign-inference` de chan doan.
Khong chia se log chua loc neu co token/du lieu nhay cam.

## Bang chung replay ban dau

`data/benchmarks/mac-aws-seoul-ssh-20261103.json` (gitignored): 20 clip co san,
16 frame JPEG, 1 round sau 2 warmup moi backend, tung request noi tiep.
AWS truy cap qua TCP forward tren SSH, KHONG phai HTTPS/WSS cong khai.

- AWS send-to-prediction median `798.27 ms`, P95 `1127.04 ms`.
- Application RTT AWS median `108.41 ms`.
- 20/20 cap AWS/Mac cung status va nhan. Day la parity, khong phai accuracy.
- Mac cung luot: median `387.96 ms`, P95 `820.04 ms`; may Mac dong thoi build/test,
  nen khong suy thanh benchmark phan cung co kiem soat.

## Replay qua public HTTPS/WSS

`data/benchmarks/mac-aws-seoul-public-20261103.json` (gitignored): 20 clip,
16 frame JPEG, 1 round, 2 warmup moi backend, request noi tiep va doi thu tu
Mac/AWS. Su dung `scripts/benchmark_mac_modal.py --modal <AWS URL>` nen key
`modal` trong JSON nay la AWS, khong phai GPU Modal. Token replay duoc ky cuc bo
bang secret hien co; khong phai test dang nhap end-to-end tu browser.

- AWS send-to-prediction median `862.06 ms`, P95 `2323.14 ms`.
- Application RTT AWS median `123.24 ms`, P95 `167.93 ms`.
- 20/20 cap AWS/Mac cung status va nhan; day la parity, khong phai accuracy.
- Mac cung luot median `465.34 ms`, P95 `1969.10 ms`. Khong suy thanh so sanh
  phan cung co kiem soat; dieu kien mang va tai may co the thay doi.

Ca hai replay khong gom camera, phan doan cu chi, encode hay UI; khong suy ra
latency model thuan, camera-to-display, nhieu nguoi dung, production readiness
hay do tre G7e. Chua test camera tren thiet bi that hoac capacity.
