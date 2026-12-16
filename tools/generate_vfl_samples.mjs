import fs from "node:fs/promises";
import { SpreadsheetFile, Workbook } from "@oai/artifact-tool";

const outputDir = new URL("../outputs/01a03e45-218d-77a2-8c7f-9c0747f4f92d/", import.meta.url).pathname;

const headers = [
  "一级feature",
  "skip",
  "二级feature",
  "skip",
  "testpoint",
  "skip",
  "测试方式",
  "covergroup",
  "coverpoint",
];

const commonMethods = ["UVM random", "Directed", "UVM + Assertion", "Formal", "仿真", "Simulation + SVA"];

const majorDescriptions = {
  "Link Training": "覆盖物理链路检测、训练、速率/宽度协商以及 LTSSM 异常恢复流程。",
  "Transaction Layer": "覆盖 PCIe 事务层报文的接收、生成、路由、属性和协议合法性处理。",
  "Data Link": "覆盖序号、ACK/NAK、重放缓存以及数据链路可靠传输机制。",
  "Flow Control": "覆盖各类信用初始化、更新、消耗以及内外部反压传播。",
  Configuration: "覆盖配置空间寄存器、BAR、能力结构和配置访问副作用。",
  Interrupt: "覆盖 MSI、MSI-X、Legacy 中断生成、屏蔽和 pending 管理。",
  "Error Handling": "覆盖错误检测、记录、优先级、上报以及可恢复/不可恢复处理。",
  "Internal Whitebox": "针对内部 FIFO、仲裁器、指针、缓存和状态机开展白盒检查。",
  "Low Power & Reset": "覆盖复位、低功耗状态、唤醒、时钟控制和状态保持。",
  "Descriptor Fetch": "覆盖 DMA 描述符读取、预取、Tag 匹配和读取异常处理。",
  "Descriptor Decode": "覆盖描述符字段解析、合法性检查和控制属性解释。",
  "Data Mover": "覆盖 DMA 读写数据通路、突发拆分、对齐和错误传播。",
  "Queue Manager": "覆盖描述符环形队列、Head/Tail 指针和队列边界状态。",
  "Channel Scheduler": "覆盖多通道调度、仲裁、公平性和饥饿保护。",
  Completion: "覆盖完成状态写回、中断合并和事务结束处理。",
  "Reset / Clock": "覆盖 DMA 生命周期中的软复位、冷复位和时钟门控行为。",
  "Power State": "覆盖电源控制状态机的正常、异常和紧急状态迁移。",
  "Reset Control": "覆盖多电源域复位的产生、过滤、同步和释放顺序。",
  "Clock Control": "覆盖时钟门控、强制开启、活动检测和无毛刺控制。",
  Isolation: "覆盖电源域隔离、钳位值、握手和时序约束。",
  Retention: "覆盖寄存器保存、恢复、校验和低功耗数据保持。",
  "Power Interface": "覆盖电源管理请求、响应、仲裁和反压接口。",
  "Register Interface": "覆盖电源控制 CSR 的读写属性、权限和并发更新。",
  "Fault Handling": "覆盖电源、时钟、复位和隔离故障的检测与恢复。",
  "Formal Special": "覆盖边界值、非法编码和长时间阻塞等 Formal 特殊场景。",
  "System Scenario": "覆盖多个电源事件、复位事件和软件访问并发发生的系统场景。",
};

const secondaryDescriptions = {
  "Link Training|LTSSM": "分解 LTSSM 各状态迁移、超时、降级训练及非法状态恢复测试。",
  "Transaction Layer|TLP RX": "检查不同类型接收 TLP 的解析、合法性、错误分类及内部转发。",
  "Transaction Layer|TLP TX": "检查发送 TLP 的组包、字段生成、拆包和连续发送能力。",
  "Data Link|Replay / ACK": "检查 ACK/NAK 处理、Replay Timer、序号回绕和 Replay Buffer。",
  "Flow Control|Credit": "检查 P/NP/Cpl 信用的初始化、更新、边界值和阻塞恢复。",
  "Configuration|Config Space": "检查配置寄存器访问、只读/可写属性、BAR 和 FLR 行为。",
  "Interrupt|MSI/MSI-X": "检查中断消息、Vector Mask、PBA、合并及模式切换。",
  "Error Handling|AER": "检查 AER 状态、Mask、Severity、Header Log 和错误消息。",
  "Internal Whitebox|FIFO / Arbiter": "检查 PCIe 内部 FIFO 指针、占用率、仲裁公平性及稳定性。",
  "Low Power & Reset|PM / Reset": "检查 PERST、Warm Reset、链路低功耗和唤醒相关行为。",
  "Descriptor Fetch|Read Request": "检查描述符读取请求拆分、并发、Tag、Completion 和预取控制。",
  "Descriptor Decode|Field Validation": "检查描述符地址、长度、Opcode、Flag、CRC 和保留字段。",
  "Data Mover|Read Path": "检查源端读请求、对齐、突发边界、乱序返回及读侧反压。",
  "Data Mover|Write Path": "检查目的端写数据、Byte Enable、响应、顺序及写侧反压。",
  "Queue Manager|Head / Tail": "检查环形队列 Head/Tail 更新、空满判断、回绕和占用率。",
  "Channel Scheduler|Arbitration": "检查轮询、固定优先级、加权仲裁、阻塞和饥饿保护。",
  "Completion|Writeback / IRQ": "检查完成状态写回、错误信息、中断阈值和定时器。",
  "Error Handling|Recovery": "检查 DMA 错误隔离、重试、停止、清除和日志保持。",
  "Internal Whitebox|FIFO / Buffer": "检查 DMA 内部 FIFO、Skid Buffer、Tag Bitmap 和复位状态。",
  "Reset / Clock|Lifecycle": "检查 DMA 冷/热/通道复位、跨时钟和时钟门控生命周期。",
  "Power State|State Transition": "检查 OFF、BOOT、ACTIVE、RETENTION、SAFE 等状态迁移。",
  "Reset Control|Reset Sequencing": "检查 POR、软件复位、脉宽过滤、同步和下游释放顺序。",
  "Clock Control|Clock Gating": "检查 Idle 判定、门控延迟、强制开启和无毛刺要求。",
  "Isolation|Clamp Control": "检查 Isolation 时序、Clamp Pattern、握手和超时故障。",
  "Retention|Save / Restore": "检查 Retention Save/Restore、奇偶校验和 Reset 交互。",
  "Power Interface|Handshake / Backpressure": "检查 Valid/Ready、Ack、错误响应、仲裁和反压保持。",
  "Register Interface|CSR Access": "检查 CSR 读写属性、Byte Enable、权限和并发访问。",
  "Fault Handling|Detection / Recovery": "检查 Fault 捕获、优先级、Sticky 状态、重试和中断。",
  "Formal Special|Boundary / Illegal Value": "检查计数器边界、非法状态、Set/Clear 竞争和无限阻塞。",
  "System Scenario|Concurrent Events": "检查睡眠、唤醒、复位、故障和软件操作的并发组合。",
};

function makeRows(groups) {
  const rows = [];
  let previousMajor = null;
  for (const group of groups) {
    group.points.forEach((point, index) => {
      const method = Array.isArray(group.method)
        ? group.method[index % group.method.length]
        : group.method || commonMethods[index % commonMethods.length];
      const showMajor = index === 0 && group.major !== previousMajor;
      const showSecondary = index === 0;
      const sequence = String(index + 1).padStart(2, "0");
      const testpointPrefix = group.testpointPrefix || group.coverpointPrefix.replace(/^cp_/, "tp_");
      rows.push([
        showMajor ? group.major : "",
        showMajor ? majorDescriptions[group.major] || `${group.major} 相关功能验证。` : "",
        showSecondary ? group.secondary : "",
        showSecondary
          ? secondaryDescriptions[`${group.major}|${group.secondary}`] || `${group.secondary} 相关测试点分解。`
          : "",
        `${testpointPrefix}_${sequence}`,
        point,
        method,
        group.covergroup,
        `${group.coverpointPrefix}_${sequence}`,
      ]);
    });
    previousMajor = group.major;
  }
  if (rows.length !== 100) {
    throw new Error(`Expected 100 VFL rows, got ${rows.length}`);
  }
  return rows;
}

const pcieRows = makeRows([
  {
    major: "Link Training",
    secondary: "LTSSM",
    method: ["UVM + SVA", "Formal", "仿真"],
    covergroup: "cg_ltssm",
    coverpointPrefix: "cp_ltssm",
    points: [
      "Check Detect.Active -> Polling.Active transition after receiver detected",
      "无对端连接时 LTSSM 保持 Detect.Quiet，并周期性重新检测",
      "Polling.Configuration timeout 后返回 Detect 状态",
      "Verify Recovery.RcvrLock entered when symbol lock is lost",
      "Gen1 link up 后请求升速到 Gen2，确认 Recovery 流程完整",
      "Link width negotiation from x4 downtrain to x2 when lane2/3 unavailable",
      "Hot reset ordered set received in L0，检查进入 Hot Reset state",
      "Disable Link bit set 后 LTSSM 进入 Disabled，清除后可重新训练",
      "检查 LTSSM onehot 状态编码，不允许同时出现两个 active state",
      "LTSSM state 使用非法编码 5'b11111 时 next cycle recovery to Detect",
    ],
  },
  {
    major: "Transaction Layer",
    secondary: "TLP RX",
    method: ["UVM random", "Directed", "Simulation + Assertion"],
    covergroup: "cg_rx_tlp",
    coverpointPrefix: "cp_rx_tlp",
    points: [
      "Receive 3DW Memory Read request with aligned address and legal length",
      "接收 4DW Memory Write，payload length=1DW，检查 data forwarding",
      "Unsupported Request type shall generate UR completion",
      "Malformed TLP with inconsistent length and payload is dropped and logged",
      "Poisoned Memory Write EP=1 正常接收并上报 poisoned status",
      "ECRC check enabled: bad digest TLP triggers ECRC error indication",
      "ECRC check disabled 时携带错误 digest 的 TLP 不应被丢弃",
      "Receive zero-length Memory Read encoding and check 1024DW semantic handling",
      "连续接收 posted/non-posted/completion 混合流量，检查分类 FIFO",
      "RX header 中 reserved bit 非零时记录 malformed request",
    ],
  },
  {
    major: "Transaction Layer",
    secondary: "TLP TX",
    method: ["UVM random", "Directed"],
    covergroup: "cg_tx_tlp",
    coverpointPrefix: "cp_tx_tlp",
    points: [
      "Generate Memory Read TLP for 32-bit address below 4GB",
      "Generate 4DW Memory Read for address above 4GB",
      "Memory Write payload spans maximum configured payload size",
      "Split request when payload exceeds Max_Payload_Size",
      "Requester ID/Tag/TC/Attr fields are copied from command descriptor",
      "Relaxed Ordering attribute set，检查 TX header 对应 bit",
      "No Snoop attribute clear/set cross with traffic class",
      "TX ECRC generation enabled and digest matches packet content",
      "TX packet 在 internal retry 后 sequence number 不重复分配",
      "Back-to-back zero-gap TLP transmission at maximum link utilization",
    ],
  },
  {
    major: "Data Link",
    secondary: "Replay / ACK",
    method: ["UVM + Assertion", "Directed"],
    covergroup: "cg_dll_replay",
    coverpointPrefix: "cp_replay",
    points: [
      "ACK received before replay timer expiry releases acknowledged entries",
      "NAK received triggers replay from requested sequence number",
      "Replay timer timeout 后重发 replay buffer 中未确认 TLP",
      "Duplicate ACK does not free an unacknowledged replay entry",
      "Sequence number wraps from 12'hFFF to 12'h000 without losing ordering",
      "Replay buffer full 时 block new non-DLLP packet acceptance",
      "ACK/NAK DLLP CRC error shall be ignored and counted",
      "连续两次 replay timeout 后仍保持相同 TLP 顺序",
      "Replay 中遇到 link down，清空 outstanding tracking state",
      "Replay buffer read/write pointer simultaneously wrap at depth boundary",
    ],
  },
  {
    major: "Flow Control",
    secondary: "Credit",
    method: ["UVM random", "Formal", "Simulation + SVA"],
    covergroup: "cg_fc_credit",
    coverpointPrefix: "cp_fc",
    points: [
      "Initial Flow Control exchanges P/NP/Cpl header and data credits",
      "Posted header credit reaches zero，TX shall stop sending posted TLP",
      "NP credit returned 后恢复发送 blocked Memory Read request",
      "Completion data credit update saturates without counter overflow",
      "Received FC update with lower cumulative value handles modulo arithmetic",
      "Credit counter underflow property：available credit never becomes negative",
      "所有 credit counters 取最大值时接收 UpdateFC DLLP",
      "Header credit available but data credit insufficient 时禁止发送 payload TLP",
      "Backpressure on internal TX interface while link credit remains available",
      "Internal sink release backpressure 后 packet ordering remains unchanged",
    ],
  },
  {
    major: "Configuration",
    secondary: "Config Space",
    method: ["Directed", "UVM random"],
    covergroup: "cg_cfg",
    coverpointPrefix: "cp_cfg",
    points: [
      "Vendor ID and Device ID read after cold reset",
      "Command.MemorySpaceEnable controls Memory request acceptance",
      "Bus Master Enable=0 时本端不得发起 Memory request",
      "Write read-only Status fields and confirm value unchanged",
      "Byte-enable partial write to Command register",
      "BAR0 sizing probe with all-one write returns implemented mask",
      "Unsupported configuration address returns successful completion with zero data",
      "Function Level Reset clears function state but preserves sticky error log",
      "Max_Payload_Size programmed above supported value is rejected",
      "并发 config read 与内部状态更新，readback 不应出现 torn value",
    ],
  },
  {
    major: "Interrupt",
    secondary: "MSI/MSI-X",
    method: ["Directed", "UVM random"],
    covergroup: "cg_interrupt",
    coverpointPrefix: "cp_irq",
    points: [
      "MSI enabled: single interrupt generates one Memory Write message",
      "MSI disabled 时内部 irq request 保持 pending，不发送消息",
      "Multiple Message Enable selects correct MSI vector bits",
      "MSI-X table entry masked 时设置 pending bit array",
      "Unmask MSI-X vector with pending bit triggers exactly one interrupt",
      "MSI-X function mask blocks all vectors",
      "Interrupt address 64-bit mode assembles upper/lower registers correctly",
      "Back-to-back same-vector interrupt requests are not lost",
      "FLR during pending MSI-X clears transient request state",
      "MSI 与 legacy INTx mode switch 不产生额外脉冲",
    ],
  },
  {
    major: "Error Handling",
    secondary: "AER",
    method: ["Directed", "UVM + Assertion"],
    covergroup: "cg_aer",
    coverpointPrefix: "cp_aer",
    points: [
      "Correctable Receiver Error sets status and optional interrupt",
      "Bad TLP and Bad DLLP status bits can be set independently",
      "Unsupported Request captures header log of first unmasked error",
      "Fatal error severity drives error message type ERR_FATAL",
      "Error mask bit prevents interrupt but status remains observable",
      "Multiple simultaneous errors preserve first-error pointer priority",
      "Write-one-to-clear AER status clears only selected bits",
      "Header log not overwritten until current error status is cleared",
      "Malformed completion with unexpected tag raises Uncorrectable error",
      "ECRC error 与 poisoned TLP 同时出现时分类符合优先级规则",
    ],
  },
  {
    major: "Internal Whitebox",
    secondary: "FIFO / Arbiter",
    method: ["Formal", "UVM + Assertion", "白盒仿真"],
    covergroup: "cg_wb",
    coverpointPrefix: "cp_wb",
    points: [
      "RX completion FIFO full/empty flags are mutually exclusive except depth=0 config",
      "FIFO write pointer wrap 后 next write targets entry zero",
      "Simultaneous push/pop keeps occupancy unchanged",
      "Arbiter grants posted traffic within configured starvation bound",
      "Round-robin pointer advances only after accepted grant",
      "所有 request 为 0 时 grant vector 必须为 0",
      "arb_req 取 X/Z 的仿真注入场景应被 assertion 捕获",
      "Skid buffer valid remains stable while downstream ready=0",
      "Reset asserted in middle of packet clears partial assembly state",
      "Internal tag CAM never contains duplicate valid tags",
    ],
  },
  {
    major: "Low Power & Reset",
    secondary: "PM / Reset",
    method: ["Directed", "Formal", "仿真"],
    covergroup: "cg_pm_reset",
    coverpointPrefix: "cp_pm",
    points: [
      "Fundamental reset returns LTSSM and credit logic to initial state",
      "PERST# deassertion with reference clock stable starts link training",
      "进入 L1 后停止非必要时钟并保持 wake event 检测",
      "PME request wakes link from low-power state",
      "Surprise link down clears outstanding non-posted requests",
      "Warm reset preserves configuration fields marked sticky",
      "Async reset deassertion is synchronized before state machines run",
      "Reset pulse shorter than minimum filter window is ignored",
      "L0s exit latency counter boundary values min/max",
      "Link disabled while internal FIFO non-empty reports discarded transaction",
    ],
  },
]);

// Intentional issues for review experiments.
pcieRows[15][0] = "transaction layer ";
pcieRows[20][2] = "TLP transmit";
pcieRows[33][4] = pcieRows[32][4];
pcieRows[33][5] = pcieRows[32][5];
pcieRows[33][8] = "cp_replay_dup_timeout";
pcieRows[47][5] = "Internal sink release back-pressure 后 packet order shall remain unchanged";
pcieRows[56][7] = "";
pcieRows[63][5] = "MSI disabled 时内部 irq request 直接丢弃，不发送消息";
pcieRows[71][6] = "sim";
pcieRows[88][4] = "";
pcieRows[94][1] = "Y";

const dmaRows = makeRows([
  {
    major: "Descriptor Fetch",
    secondary: "Read Request",
    method: ["UVM random", "Directed", "Simulation + SVA"],
    covergroup: "cg_desc_fetch",
    coverpointPrefix: "cp_fetch",
    points: [
      "Fetch one 32-byte descriptor from aligned host address",
      "Descriptor address crosses 4KB boundary and request is split correctly",
      "Ring wrap：tail descriptor 位于 ring 最后一个 entry",
      "Outstanding descriptor reads reach configured maximum",
      "Completion returns out of order and is matched by request tag",
      "Short completion for descriptor fetch triggers malformed descriptor error",
      "Completion timeout retries according to retry_limit",
      "PCIe backpressure prevents new descriptor request without losing head pointer",
      "Descriptor prefetch disabled 时仅获取当前 head entry",
      "Descriptor prefetch enabled fills cache up to high watermark",
    ],
  },
  {
    major: "Descriptor Decode",
    secondary: "Field Validation",
    method: ["Directed", "UVM random", "Formal"],
    covergroup: "cg_desc_decode",
    coverpointPrefix: "cp_desc",
    points: [
      "Decode source address, destination address and transfer length",
      "Length=0 descriptor treated as no-op and reports completion",
      "Length field all ones 16'hFFFF executes maximum legal transfer",
      "Reserved opcode value shall set descriptor format error",
      "Reserved bits non-zero are ignored but captured in debug status",
      "Interrupt-on-completion flag controls completion interrupt generation",
      "End-of-chain flag stops fetching the next descriptor",
      "Descriptor ownership bit=0 时不消费该 entry",
      "Endian conversion option swaps descriptor dwords before decode",
      "Descriptor CRC mismatch prevents data movement",
    ],
  },
  {
    major: "Data Mover",
    secondary: "Read Path",
    method: ["UVM random", "Directed"],
    covergroup: "cg_read_path",
    coverpointPrefix: "cp_rd",
    points: [
      "Aligned 64-byte source read issues single burst",
      "Unaligned source address generates first partial beat",
      "Transfer length smaller than bus beat uses correct byte enable",
      "Maximum burst length limited by programmable max_burst",
      "Read request crossing 4KB boundary is split",
      "Multiple channels issue reads concurrently without tag collision",
      "Read response error marks descriptor failed and stops write path",
      "Read reorder buffer returns data in descriptor order",
      "Source interface ready=0 applies backpressure to request scheduler",
      "Outstanding read counter reaches zero before channel completion",
    ],
  },
  {
    major: "Data Mover",
    secondary: "Write Path",
    method: ["UVM random", "Directed", "Simulation + Assertion"],
    covergroup: "cg_write_path",
    coverpointPrefix: "cp_wr",
    points: [
      "Aligned destination write with full-byte strobe",
      "Destination unaligned at byte offset 3 merges first beat correctly",
      "Last beat byte enable matches residual transfer length",
      "Write response arrives after all write data beats",
      "Write response error is associated with correct channel",
      "Destination backpressure holds valid/data/strobe stable",
      "Backpressure toggles every cycle during long burst",
      "Write FIFO full propagates backpressure to read response path",
      "Concurrent descriptors targeting same address preserve programmed order",
      "Zero-latency ready does not create combinational valid loop",
    ],
  },
  {
    major: "Queue Manager",
    secondary: "Head / Tail",
    method: ["Formal", "UVM + Assertion", "Directed"],
    covergroup: "cg_queue",
    coverpointPrefix: "cp_queue",
    points: [
      "Software updates tail pointer from empty to one pending descriptor",
      "Head pointer advances after descriptor acceptance",
      "Head pointer does not advance when descriptor ownership is invalid",
      "Ring full detection for head one entry behind tail",
      "Ring empty detection when head equals tail",
      "Head and tail wrap from max index to zero",
      "Ring size programmed to minimum supported value 2",
      "Ring size field zero is rejected and sets configuration error",
      "Concurrent software tail write and hardware head update",
      "Formal property：queue occupancy remains within 0..ring_size-1",
    ],
  },
  {
    major: "Channel Scheduler",
    secondary: "Arbitration",
    method: ["Formal", "UVM random", "白盒仿真"],
    covergroup: "cg_sched",
    coverpointPrefix: "cp_sched",
    points: [
      "Round-robin arbitration across four continuously requesting channels",
      "Fixed-priority mode always grants highest eligible channel",
      "Weighted arbitration meets configured 4:2:1:1 ratio over long window",
      "Blocked channel does not prevent other channels from making progress",
      "Channel becomes idle immediately after final descriptor completion",
      "Starvation counter boundary triggers forced grant",
      "All channel request bits zero implies grant vector zero",
      "Grant remains stable while downstream accept=0",
      "Onehot0 assertion on internal channel grant vector",
      "Scheduler state illegal encoding recovers to IDLE",
    ],
  },
  {
    major: "Completion",
    secondary: "Writeback / IRQ",
    method: ["Directed", "UVM random"],
    covergroup: "cg_completion",
    coverpointPrefix: "cp_cpl",
    points: [
      "Successful descriptor writes completion status to host memory",
      "Failed descriptor writes error code and failing address",
      "Writeback address aligned to configured completion entry size",
      "Interrupt generated after completion writeback is accepted",
      "Interrupt coalescing threshold reached by N completions",
      "Interrupt timer expires before threshold and generates interrupt",
      "Masked channel interrupt accumulates pending status",
      "Clear interrupt while new completion arrives in same cycle",
      "Completion writeback backpressured by host interface",
      "End-of-chain descriptor produces final completion exactly once",
    ],
  },
  {
    major: "Error Handling",
    secondary: "Recovery",
    method: ["Directed", "UVM + Assertion"],
    covergroup: "cg_dma_error",
    coverpointPrefix: "cp_err",
    points: [
      "Descriptor format error stops affected channel only",
      "Global fatal bus error halts all channels",
      "Software clear error returns channel to idle",
      "Retryable read timeout reissues request with same descriptor context",
      "Retry count exceeds limit and records terminal error",
      "Error log captures first error until software clear",
      "Simultaneous errors use documented priority encoding",
      "Reset during error recovery clears retry state",
      "Poisoned read data is not forwarded to destination",
      "Error interrupt backpressure does not lose error status",
    ],
  },
  {
    major: "Internal Whitebox",
    secondary: "FIFO / Buffer",
    method: ["Formal", "白盒仿真", "Simulation + SVA"],
    covergroup: "cg_dma_wb",
    coverpointPrefix: "cp_wb",
    points: [
      "Descriptor FIFO simultaneous push/pop keeps occupancy constant",
      "Data FIFO full prevents upstream read acceptance",
      "Data FIFO empty prevents downstream write valid",
      "FIFO read/write pointers wrap at configured depth",
      "Occupancy counter never exceeds FIFO depth",
      "Skid buffer holds payload stable under three-cycle backpressure",
      "Tag allocator never grants same tag to two outstanding reads",
      "Free-tag bitmap all zero blocks new issue",
      "X injection on FIFO valid is detected by assertion",
      "Reset clears valid bits before allowing new traffic",
    ],
  },
  {
    major: "Reset / Clock",
    secondary: "Lifecycle",
    method: ["Directed", "Formal", "仿真"],
    covergroup: "cg_dma_reset",
    coverpointPrefix: "cp_reset",
    points: [
      "Cold reset initializes all channel head pointers to zero",
      "Warm reset preserves software configuration but stops active transfer",
      "Channel soft reset drains or discards outstanding traffic per policy",
      "Reset asserted while destination is backpressured",
      "Clock gating enters idle after all channels quiesce",
      "New descriptor request ungates clock within required latency",
      "Clock enable remains asserted while any FIFO is non-empty",
      "Asynchronous reset deassertion is synchronized in each clock domain",
      "Source and destination clocks run at unrelated frequencies",
      "Clock stopped during reset does not leave stale valid state",
    ],
  },
]);

dmaRows[7][2] = "Desc fetch";
dmaRows[12][5] = "Length field=0 means maximum 64KB transfer";
dmaRows[17][1] = "skip";
dmaRows[28][4] = dmaRows[27][4];
dmaRows[28][5] = dmaRows[27][5];
dmaRows[28][8] = "cp_rd_duplicate_order";
dmaRows[36][5] = "Destination back-pressure should hold vld and payload stable";
dmaRows[44][0] = "queue mgr";
dmaRows[53][7] = "schedule_cg";
dmaRows[67][6] = "manual check";
dmaRows[82][8] = "";
dmaRows[91][5] = "Warm reset clears software configuration and stops active transfer";
dmaRows[97][5] = "maybe";

const powerRows = makeRows([
  {
    major: "Power State",
    secondary: "State Transition",
    method: ["Formal", "Directed", "Simulation + SVA"],
    covergroup: "cg_pwr_state",
    coverpointPrefix: "cp_state",
    points: [
      "POR release 后控制器从 OFF 进入 BOOT 状态",
      "BOOT prerequisites satisfied transitions to ACTIVE",
      "ACTIVE 收到 sleep_req 后依次进入 QUIESCE 和 RETENTION",
      "RETENTION wake event restores ACTIVE state",
      "Power-down request rejected while critical transaction is pending",
      "Emergency shutdown forces immediate transition to OFF",
      "State transition timeout sets fault and enters SAFE state",
      "所有合法状态编码均只有一个 bit 为 1",
      "Illegal state 6'b101010 recovers to SAFE on next clock",
      "Simultaneous sleep_req and wake_req follows documented priority",
    ],
  },
  {
    major: "Reset Control",
    secondary: "Reset Sequencing",
    method: ["Directed", "Formal", "仿真"],
    covergroup: "cg_reset_seq",
    coverpointPrefix: "cp_rst",
    points: [
      "POR assertion immediately asserts all downstream resets",
      "POR deassert waits reference clock stable for programmable cycles",
      "Core reset is released after bus reset according to sequence",
      "Software reset affects selected domain only",
      "Warm reset preserves retention registers",
      "Reset request during power-down sequence is accepted safely",
      "Reset pulse shorter than glitch filter threshold is ignored",
      "Reset pulse exactly at minimum width is accepted",
      "Async reset deassertion passes two-flop synchronizer",
      "Reset ack timeout sets reset-sequence fault",
    ],
  },
  {
    major: "Clock Control",
    secondary: "Clock Gating",
    method: ["UVM random", "Simulation + Assertion", "Formal"],
    covergroup: "cg_clk_gate",
    coverpointPrefix: "cp_clk",
    points: [
      "Idle domain clock is gated after idle_count expires",
      "Incoming request ungates clock before request is sampled",
      "Clock enable remains high while local FIFO is non-empty",
      "Debug force-on overrides automatic clock gating",
      "Scan mode forces all functional clocks on",
      "Clock gate enable changes only while source clock is low",
      "Rapid idle/active toggling does not create runt pulse",
      "Clock gate counter min value zero disables delay",
      "Clock gate counter max value produces expected delay",
      "Unknown activity input is detected and prevents unsafe gating",
    ],
  },
  {
    major: "Isolation",
    secondary: "Clamp Control",
    method: ["Formal", "Directed", "UVM + SVA"],
    covergroup: "cg_iso",
    coverpointPrefix: "cp_iso",
    points: [
      "Isolation asserted before source power switch turns off",
      "Isolation released only after destination supply is stable",
      "Clamp-to-zero output when isolated",
      "Clamp-to-one signal uses configured safe value",
      "Multi-bit bus isolation applies safe pattern 32'h0000_FFFF",
      "Isolation request and acknowledge handshake completes",
      "Missing isolation acknowledge triggers timeout fault",
      "Software force isolation overrides automatic sequence",
      "Backpressure asserted upstream while isolation is active",
      "Formal property：powered-off domain never drives unclamped value",
    ],
  },
  {
    major: "Retention",
    secondary: "Save / Restore",
    method: ["Directed", "Formal", "白盒仿真"],
    covergroup: "cg_retention",
    coverpointPrefix: "cp_ret",
    points: [
      "Retention save captures configured register bank",
      "Retention restore returns exact pre-sleep values",
      "Non-retention register resets to default after wake",
      "Save request held until retention acknowledge",
      "Restore request issued only after power-good",
      "Retention acknowledge timeout enters SAFE state",
      "Back-to-back sleep cycles preserve latest saved value",
      "Reset during retention clears saved-valid flag",
      "Retention data parity error raises fault",
      "Formal compare saved and restored shadow registers",
    ],
  },
  {
    major: "Power Interface",
    secondary: "Handshake / Backpressure",
    method: ["UVM random", "Directed", "Simulation + SVA"],
    covergroup: "cg_pwr_if",
    coverpointPrefix: "cp_if",
    points: [
      "Power manager request accepted when controller ready=1",
      "ready=0 时 request 和 payload 保持稳定",
      "Backpressure lasts maximum configured latency then releases",
      "Request withdrawn before acceptance does not start sequence",
      "Duplicate request while busy is ignored and logged",
      "Ack asserted for exactly one cycle after successful operation",
      "Error response includes failing domain identifier",
      "Two domain requests arrive same cycle and are arbitrated",
      "High-priority thermal shutdown bypasses normal backpressure",
      "Interface valid/ready never becomes X after reset release",
    ],
  },
  {
    major: "Register Interface",
    secondary: "CSR Access",
    method: ["UVM random", "Directed"],
    covergroup: "cg_csr",
    coverpointPrefix: "cp_csr",
    points: [
      "Read power-state status register after reset",
      "Write software sleep request bit and observe self-clear",
      "Write-one-to-clear fault status",
      "Read-only power-good bits ignore writes",
      "Byte-enable partial write to policy register",
      "Back-to-back CSR read/write with no idle cycle",
      "CSR bus backpressure holds response stable",
      "Access unmapped address returns decode error",
      "Privileged register write rejected in user mode",
      "Concurrent hardware status update and software clear",
    ],
  },
  {
    major: "Fault Handling",
    secondary: "Detection / Recovery",
    method: ["Directed", "Formal", "UVM + Assertion"],
    covergroup: "cg_fault",
    coverpointPrefix: "cp_fault",
    points: [
      "Power-good drops unexpectedly in ACTIVE state",
      "Clock monitor detects missing clock pulses",
      "Reset sequence timeout records failing step",
      "Isolation sequence violation raises fatal fault",
      "Retention parity error selects recovery path",
      "Multiple faults use documented priority encoder",
      "First fault information remains sticky until software clear",
      "Recoverable fault retry succeeds on second attempt",
      "Retry limit reached transitions controller to SAFE",
      "Fault interrupt backpressure does not lose pending status",
    ],
  },
  {
    major: "Formal Special",
    secondary: "Boundary / Illegal Value",
    method: "Formal",
    covergroup: "cg_formal_boundary",
    coverpointPrefix: "cp_formal",
    points: [
      "All timeout counters at minimum value zero",
      "All timeout counters at maximum representable value",
      "Power-domain index equals last implemented domain",
      "Power-domain index above implemented range is rejected",
      "State vector all-zero encoding enters SAFE",
      "State vector all-one encoding enters SAFE",
      "Simultaneous set and clear of sticky fault follows set-dominant rule",
      "Request remains asserted indefinitely while ready stays low",
      "Acknowledge arrives on exact timeout boundary",
      "Assume-guarantee check for no combinational loop across handshakes",
    ],
  },
  {
    major: "System Scenario",
    secondary: "Concurrent Events",
    method: ["UVM random", "Directed", "Formal"],
    covergroup: "cg_system",
    coverpointPrefix: "cp_sys",
    points: [
      "Sleep request arrives while CSR write is pending",
      "Warm reset asserted during retention save",
      "Thermal shutdown occurs during wake-up sequence",
      "Power-good glitch during isolation release",
      "Clock fault and reset request occur in same cycle",
      "Two domains enter retention concurrently",
      "One domain wakes while another powers down",
      "Debug force-on enabled during emergency shutdown",
      "Software clears fault while hardware sets new fault",
      "Repeated sleep/wake stress for 1000 randomized cycles",
    ],
  },
]);

powerRows[8][2] = "state machine";
powerRows[12][5] = "Warm reset clears all retention registers";
powerRows[22][0] = "Clk Ctrl";
powerRows[31][4] = powerRows[30][4];
powerRows[31][5] = powerRows[30][5];
powerRows[31][8] = "cp_iso_duplicate";
powerRows[44][7] = "ret_cg";
powerRows[53][5] = "ready=0 时 req and payload keep stable";
powerRows[58][6] = "uvm";
powerRows[65][8] = "";
powerRows[74][1] = "N/A";
powerRows[82][4] = "";
powerRows[90][0] = "system scenario ";

const workbookSpecs = [
  {
    filename: "pcie_endpoint_vfl_sample.xlsx",
    sheetName: "PCIe_EP_VFL",
    rows: pcieRows,
    headerColor: "#1F4E78",
    accentColor: "#D9EAF7",
    anomalies: [17, 35, 65, 90],
  },
  {
    filename: "dma_descriptor_engine_vfl_sample.xlsx",
    sheetName: "DMA_VFL",
    rows: dmaRows,
    headerColor: "#548235",
    accentColor: "#E2F0D9",
    anomalies: [14, 30, 69, 93],
  },
  {
    filename: "power_reset_controller_vfl_sample.xlsx",
    sheetName: "PWR_RST_VFL",
    rows: powerRows,
    headerColor: "#C65911",
    accentColor: "#FCE4D6",
    anomalies: [14, 33, 76, 84],
  },
];

async function buildWorkbook(spec) {
  const workbook = Workbook.create();
  const sheet = workbook.worksheets.add(spec.sheetName);
  sheet.showGridLines = false;
  sheet.freezePanes.freezeRows(1);

  sheet.getRange("A1:I1").values = [headers];
  sheet.getRange("A2:I101").values = spec.rows;

  sheet.getRange("A1:I1").format = {
    fill: spec.headerColor,
    font: { bold: true, color: "#FFFFFF", size: 11 },
    horizontalAlignment: "center",
    verticalAlignment: "center",
    wrapText: true,
    borders: { preset: "outside", style: "medium", color: spec.headerColor },
  };
  sheet.getRange("A1:I1").format.rowHeight = 28;

  const dataRange = sheet.getRange("A2:I101");
  dataRange.format = {
    font: { color: "#1F2937", size: 10 },
    verticalAlignment: "center",
    wrapText: true,
    borders: {
      insideHorizontal: { style: "thin", color: "#E5E7EB" },
      bottom: { style: "thin", color: "#E5E7EB" },
    },
  };
  dataRange.format.rowHeight = 46;
  sheet.getRange("E2:E101").format.horizontalAlignment = "center";
  sheet.getRange("G2:G101").format.horizontalAlignment = "center";

  const widths = [17, 34, 20, 38, 22, 62, 18, 22, 22];
  widths.forEach((width, index) => {
    sheet.getRangeByIndexes(0, index, 101, 1).format.columnWidth = width;
  });

  for (let row = 2; row <= 101; row += 10) {
    sheet.getRange(`A${row}:I${row + 9}`).format.fill = row % 20 === 2 ? "#FFFFFF" : spec.accentColor;
  }

  for (const row of spec.anomalies) {
    sheet.getRange(`A${row}:I${row}`).format.fill = "#FFF2CC";
  }
  sheet.getRange(`E${spec.anomalies[1]}`).format.font = { color: "#9C0006", italic: true, size: 10 };
  sheet.getRange(`G${spec.anomalies[2]}`).format.font = { color: "#7030A0", bold: true, size: 10 };

  const topInspection = await workbook.inspect({
    kind: "table",
    range: `${spec.sheetName}!A1:I14`,
    include: "values,formulas",
    tableMaxRows: 14,
    tableMaxCols: 9,
    maxChars: 5000,
  });
  console.log(`${spec.filename} top inspection\n${topInspection.ndjson}`);

  const bottomInspection = await workbook.inspect({
    kind: "table",
    range: `${spec.sheetName}!A96:I101`,
    include: "values,formulas",
    tableMaxRows: 6,
    tableMaxCols: 9,
    maxChars: 4000,
  });
  console.log(`${spec.filename} bottom inspection\n${bottomInspection.ndjson}`);

  const errors = await workbook.inspect({
    kind: "match",
    searchTerm: "#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A",
    options: { useRegex: true, maxResults: 50 },
    summary: "formula error scan",
  });
  console.log(`${spec.filename} error scan\n${errors.ndjson}`);

  const preview = await workbook.render({
    sheetName: spec.sheetName,
    range: "A1:I22",
    scale: 1,
    format: "png",
  });
  await fs.writeFile(
    `/private/tmp/${spec.filename.replace(/\.xlsx$/, ".png")}`,
    new Uint8Array(await preview.arrayBuffer()),
  );

  const output = await SpreadsheetFile.exportXlsx(workbook);
  await output.save(`${outputDir}${spec.filename}`);
}

await fs.mkdir(outputDir, { recursive: true });
for (const spec of workbookSpecs) {
  await buildWorkbook(spec);
}

console.log(`Created ${workbookSpecs.length} VFL samples in ${outputDir}`);
