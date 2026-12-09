# Nand2Tetris Project 12：OS Layer Implementation

## 1. 專案概述 (Project Overview)

本專案為 Hack 平台實作一套基礎作業系統（Operating System）。在 Nand2Tetris 的分層架構中，OS 位於 VM 層之上、Jack 應用程式之下，負責把底層硬體細節封裝成一致、可重用的高階 API。

核心目標：
- 提供一組標準靜態類別（Static Classes），讓 Jack 程式可直接呼叫 OS 服務。
- 將記憶體映射 I/O（Memory-Mapped I/O）與資源管理細節隱藏起來。
- 讓應用程式開發者能以 `Screen.drawPixel()`、`Keyboard.readLine()`、`String.appendChar()` 等介面撰寫程式，而不必直接操作 RAM 位址（如 16384、24576）。

## 2. 系統架構 (System Architecture)

```text
Jack Application
      ↓
OS API (Jack 標準類別)
      ↓
VM Implementation (.vm)
      ↓
Hack Hardware (CPU / RAM / Screen / Keyboard)
```

### 記憶體與 I/O 對應

| 區域 | 位址範圍 | 用途 |
|---|---:|---|
| RAM | 0 - 16383 | 程式資料、堆疊、Heap（含 OS 管理區） |
| Screen MMIO | 16384 - 24575 | 螢幕記憶體映射（256 x 512，黑白） |
| Keyboard MMIO | 24576 | 鍵盤目前按鍵碼（0 表示未按下） |

- 螢幕解析度：512（寬）x 256（高），每個 word 對應 16 個水平像素。
- 鍵盤暫存器：持續反映當前按鍵的 ASCII/特殊鍵碼。

## 3. OS 模組與 API 重點

本 OS 實作 8 個核心類別（對應 Project 12 規格）：

| 類別 | 主要職責 | 關鍵方法 | 實作重點 |
|---|---|---|---|
| `Math` | 基本數學運算 | `multiply`, `divide`, `sqrt`, `abs`, `min`, `max` | 以位元/迭代法實作乘除法；`sqrt` 採逐位逼近（或牛頓法思路）在 16-bit 範圍內求整數平方根 |
| `Memory` | RAM 存取與配置 | `peek`, `poke`, `alloc`, `deAlloc` | 以 `ram` 陣列抽象整個記憶體；維護 free list/指標管理 Heap 配置與回收 |
| `Screen` | 圖形繪製 | `drawPixel`, `drawLine`, `drawRectangle`, `drawCircle`, `clearScreen` | 針對 16-bit word 做 bitmask 的 AND/OR 更新；線段以 Bresenham/增量誤差法處理 |
| `Output` | 文字輸出 | `printChar`, `printString`, `printInt`, `println`, `backSpace` | 內建 11x8 字型點陣（`create/initMap`）；管理游標位置與捲動/換行 |
| `Keyboard` | 鍵盤輸入 | `keyPressed`, `readChar`, `readLine`, `readInt` | 輪詢 24576；處理換行、退格與字元回顯 |
| `String` | 字串物件 | `new`, `appendChar`, `eraseLastChar`, `intValue`, `setInt` | 以 `Array` 儲存字元，維護 `length`/`maxLength`；處理整數與字串互轉 |
| `Array` | 陣列物件 | `new`, `dispose` | `new` 透過 `Memory.alloc` 配置；`dispose` 透過 `Memory.deAlloc` 釋放 |
| `Sys` | 系統服務 | `init`, `halt`, `wait`, `error` | `init` 依序初始化 OS 模組並呼叫 `Main.main()`；`wait` 以忙等待迴圈近似延遲 |

## 4. 實作細節與設計重點

### 4.1 Memory：Heap 管理與直接存取
- `peek/poke` 透過單一靜態陣列（base 0）對 RAM 進行直接讀寫，是所有 MMIO 的基礎。
- `alloc(size)` 從 Heap 中尋找可用區塊並回傳基底位址；需預留 header（如區塊大小/next）以支援回收。
- `deAlloc(o)` 將區塊歸還至 free list，避免後續配置失敗。
- Jack 無自動垃圾回收（GC），因此物件生命週期必須由程式/OS 明確管理。

### 4.2 Screen：位元運算與繪圖演算法
- `drawPixel(x,y)` 需先計算目標 word 位址：`base = 16384 + (y * 32) + (x / 16)`，再用 `x % 16` 對應 bit。
- 更新像素時不可整個 word 覆寫，必須：
  - 畫黑（color=true）：`word | mask`
  - 畫白（color=false）：`word & (~mask)`
- `drawLine` 需處理水平、垂直與一般斜線（dx/dy 符號與誤差累積）。
- `drawRectangle`/`drawCircle` 可建立在像素/線段原語之上，並針對連續區塊做 word-level 最佳化以提升效能。

### 4.3 Math：有限硬體下的數值運算
- 乘法：以 shift-and-add（檢查 y 的第 i 個 bit）在 O(n) 位元數內完成。
- 除法：以長除/遞迴倍增被除數避免溢位，並處理正負號。
- `sqrt(x)`：在 0..181（因螢幕/整數範圍）或 16-bit 範圍內使用二分/逐位設定法，確保 `y^2 <= x < (y+1)^2`。

### 4.4 Keyboard / String / Output：I/O 與資料表示
- `Keyboard.keyPressed()` 直接回傳 `Memory.peek(24576)`。
- `readChar()` 採「等待按下 → 等待放開」的模式，避免同一按鍵重複讀取。
- `String` 內部以字元陣列存放內容，`intValue/setInt` 需處理負號與前導字元邊界。
- `Output` 依游標 (row, col) 將字型 bitmap 寫入 Screen 對應記憶體位置，並在列尾自動換行。

### 4.5 Sys：啟動流程
`Sys.init()` 的典型責任：
1. `Memory.init()`
2. `Math.init()`
3. `Screen.init()`
4. `Output.init()`
5. `Keyboard.init()`
6. 呼叫 `Main.main()`
7. 呼叫 `Sys.halt()`

## 5. 專案檔案結構 (Project Structure)

```text
Homework/_co/12/
├── Array.jack
├── Keyboard.jack
├── Math.jack
├── Memory.jack
├── Output.jack
├── Screen.jack
├── String.jack
├── Sys.jack
├── ArrayTest/      # Array 類別測試
├── KeyboardTest/   # Keyboard 類別測試
├── MathTest/       # Math 類別測試
├── MemoryTest/     # Memory 類別測試（含 MemoryDiag）
├── OutputTest/     # Output 類別測試
├── ScreenTest/     # Screen 類別測試
├── StringTest/     # String 類別測試
└── SysTest/        # Sys 類別測試
```

> 本資料夾（`OS(week12)/`）為 Project 12 的說明文件與實作整理；實際 OS 原始碼位於 `Homework/_co/12/`。

## 6. 建置與測試流程 (Build & Test)

### 6.1 編譯 Jack → VM
將目標 OS `.jack` 與對應測試程式放在同一資料夾後，使用 JackCompiler 編譯：

```bash
# 範例：編譯 MathTest（需先把 Math.jack 複製/覆蓋到 MathTest 目錄，依課程流程）
JackCompiler.bat Homework\_co\12\MathTest
```

（或在 Nand2Tetris 工具中對資料夾執行 Compile。）

### 6.2 在 VM Emulator 中執行單元測試
1. 開啟 `VMEmulator`。
2. 載入對應測試資料夾（如 `MathTest/`）。
3. 依測試腳本執行（如 `MathTest.tst`），比對 `*.cmp`。
4. 逐一驗證：`Math` → `Memory` → `Array` → `Screen` → `Output` → `Keyboard` → `String` → `Sys`。

### 6.3 整合測試（應用程式層）
將完整 OS 的 `.vm` 與應用程式（如 `Square`、`Pong`）放在同一目錄載入 VM Emulator：
- 驗證 `Screen` 繪圖正確性與刷新行為。
- 驗證 `Keyboard` 輸入反應與按鍵碼。
- 驗證 `String/Array/Memory` 在長時間執行下無異常（配置/釋放行為正確）。

## 7. 實作挑戰與除錯筆記 (Challenges & Debugging)

- **位元遮罩錯誤**：`drawPixel` 最常見 bug 是 bit index 方向算反，導致左右鏡像；需確認 Hack 螢幕的 bit 對應慣例。
- **邊界條件**：`drawLine` 的 dx=0 / dy=0、起終點相反、負數座標需明確處理。
- **乘除法溢位**：`multiply/divide` 在 16-bit 補數系統下要小心溢位與符號。
- **Heap 破壞**：`alloc/deAlloc` header 設計不一致會造成記憶體覆寫，表現為隨機當機。
- **輸入阻塞**：`readChar` 若未正確等待 key release，會出現重複字元。
- **效能**：`Screen` 若逐像素填滿矩形會很慢，需盡量做 word 對齊批次寫入。

## 8. 結論 (Conclusion)

透過實作 Nand2Tetris 的 OS 層，可以實際體會作業系統的本質：**抽象化（Abstraction）**。從 NAND 閘、CPU、Assembler、VM Translator、Compiler 一路到 OS API，每一層都在隱藏下層複雜度，並對上層提供更穩定的介面。

Project 12 的完成代表我們能以高階物件導向語言（Jack）驅動極簡硬體平台，並理解：
- 高階 API 與硬體 MMIO 之間的對應關係
- 記憶體配置/釋放的基本機制
- 圖形與文字輸出在底層如何由位元操作構成

這正是軟硬體協同設計（Hardware/Software Co-design）的核心精神。

## 9. 參考資料 (References)

- Nand2Tetris Course: https://www.nand2tetris.org/
- *The Elements of Computing Systems* (Nisan & Schocken), MIT Press — Project 12: Operating System
- Nand2Tetris Software Suite (JackCompiler, VMEmulator) 
