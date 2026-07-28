# 飲料店廠商帳款系統

這是一套以瀏覽器使用的多人帳款系統，可在 Windows、iPhone、iPad、Android 與 Mac 使用。

## 已完成功能

- 廠商資料管理
- 進貨與應付款登記
- 未付款、部分付款、已付款、已逾期自動判定
- 付款紀錄與匯款後五碼
- 廠商是否確認收款
- 發票、收據、匯款證明附件上傳
- 管理者、店長、一般員工三種權限
- 管理者可管理帳號
- 店長可管理廠商、刪除付款及確認鎖定帳款
- 一般員工可新增資料
- 多人修改衝突檢查
- 操作紀錄
- 手機響應式介面
- PWA 基礎設定，可加入 iPhone 主畫面

## 預設帳號

帳號：admin  
密碼：admin123

第一次登入後，請立即修改密碼。

## 本機測試

需要 Python 3.11 以上：

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

瀏覽器開啟：

```text
http://127.0.0.1:5000
```

## Windows 與 iPhone 同時使用

必須將系統放在一台持續開機的主機或雲端伺服器。

店內區域網路測試時，主機電腦啟動後，其他裝置可開啟：

```text
http://主機IP:5000
```

例如：

```text
http://192.168.1.100:5000
```

Windows 防火牆需允許 TCP 5000。

## 雲端部署

本專案已附：

- Dockerfile
- render.yaml

可部署至支援 Docker 與永久磁碟的雲端平台。部署後會得到 HTTPS 網址，Windows 與 iPhone 都使用同一網址。

## iPhone 加入主畫面

1. 使用 Safari 開啟系統網址。
2. 點選分享。
3. 選擇「加入主畫面」。
4. 之後可像 App 一樣開啟。

## 資料安全建議

正式營運前請完成：

- 修改預設管理者密碼
- 使用 HTTPS
- 每日備份資料庫及 uploads 附件
- 使用 PostgreSQL 取代 SQLite
- 設定至少 20 字元的 SECRET_KEY
- 限制附件檔案類型及容量
