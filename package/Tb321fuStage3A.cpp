// SPDX-License-Identifier: BSD-2-Clause-Patent
// TB321FU Stage 3A 100% read-only bring-up telemetry (8-core SMP, 2+ GiB 4K RAM, UFS GCC/HC/SMMU).
// Runs only when boot-arg tb321fu-stage3a=1 is present. Performs ZERO MMIO writes.
#include <IOKit/IOService.h>
#include <IOKit/IODeviceMemory.h>
#include <IOKit/IOLib.h>
#include <libkern/libkern.h>
#include <pexpert/pexpert.h>
#include <kern/thread.h>
#include <mach/vm_param.h>

extern "C" {
extern uint32_t vm_page_pages;
extern unsigned int vm_page_free_count, vm_page_wire_count;

extern volatile uint32_t armcpu_gic_ready;
extern volatile uint32_t armcpu_gic_stride;
extern volatile uint64_t armcpu_ipi_sent;
extern volatile uint64_t armcpu_ipi_interrupts;
extern volatile uint32_t armcpu_core_timer[8];
extern volatile uint32_t armcpu_core_sgi[8];
extern volatile uint32_t armcpu_smp_requested;
extern volatile uint32_t armcpu_smp_running;
extern volatile uint32_t armcpu_smp_conduit;
extern volatile uint32_t armcpu_smp_step[8];
extern volatile uint32_t armcpu_smp_mpidr[8];
extern volatile uint32_t armcpu_smp_seen_mpidr[8];
extern volatile uint32_t armcpu_smp_fail[8];
extern volatile uint32_t armcpu_boot_mpidr;
extern volatile int32_t  armcpu_smp_psci_rc[8];
extern volatile uint32_t armcpu_smp_sys[8][5];
extern volatile uint32_t armcpu_boot_sys[5];
extern volatile uint32_t armcpu_cpu_init_completed;
extern void tb321fu_warm_reset(void);
}

static uint32_t rd32 (uintptr_t base, uint32_t off)
{
  return *reinterpret_cast<volatile uint32_t *> (base + off);
}

static uintptr_t mapRo (uint64_t phys, uint64_t len, OSSharedPtr<IOMemoryMap> &keep)
{
  IODeviceMemory *mem = IODeviceMemory::withRange (phys, len);
  if (!mem) return 0;
  keep = OSSharedPtr<IOMemoryMap> (mem->map (kIOMapAnywhere | kIOMapInhibitCache), OSNoRetain);
  mem->release ();
  return keep ? static_cast<uintptr_t> (keep->getVirtualAddress ()) : 0;
}

class Tb321fuStage3A : public IOService {
  OSDeclareDefaultStructors (Tb321fuStage3A)
public:
  virtual bool start (IOService *provider) override;
  static void reportThread (void *arg, wait_result_t);
};

OSDefineMetaClassAndStructors (Tb321fuStage3A, IOService)

void Tb321fuStage3A::reportThread (void *, wait_result_t)
{
  // Wait 1.5s so secondary cores finish PSCI CPU_ON and accumulate timer/IPI ticks
  IOSleep (1500);

  printf ("\n================ TB321FU STAGE 3A TELEMETRY ================\n");
  printf ("MEM: PAGE_SIZE=%u max_mem=0x%llx (%llu MiB) pages=%u free=%u wired=%u\n",
          static_cast<unsigned> (PAGE_SIZE),
          static_cast<unsigned long long> (max_mem),
          static_cast<unsigned long long> (max_mem >> 20),
          vm_page_pages, vm_page_free_count, vm_page_wire_count);

  printf ("SMP: req=%u running=%u edge_done=%u conduit=%u boot_mpidr=0x%x gic_ready=%u stride=0x%x ipi_sent=%llu ipi_rx=%llu\n",
          armcpu_smp_requested, armcpu_smp_running, armcpu_cpu_init_completed, armcpu_smp_conduit,
          armcpu_boot_mpidr, armcpu_gic_ready, armcpu_gic_stride,
          static_cast<unsigned long long> (armcpu_ipi_sent),
          static_cast<unsigned long long> (armcpu_ipi_interrupts));
  for (unsigned i = 0; i < 8; ++i) {
    uint32_t midr = (i == 0) ? armcpu_boot_sys[4] : armcpu_smp_sys[i][4];
    printf ("  cpu%u: step=%u psci=%d fail=%u mpidr=0x%x seen=0x%x midr=0x%x timer=%u sgi=%u\n",
            i, armcpu_smp_step[i], armcpu_smp_psci_rc[i], armcpu_smp_fail[i],
            armcpu_smp_mpidr[i], armcpu_smp_seen_mpidr[i], midr,
            armcpu_core_timer[i], armcpu_core_sgi[i]);
  }

  // 100% read-only GCC + UFS HC inspect
  OSSharedPtr<IOMemoryMap> gccMap, memPhyMap, hcMap, smmuMap;
  uintptr_t gcc = mapRo (0x00177000ULL, 0x1000, gccMap);
  uintptr_t memPhy = mapRo (0x0019e000ULL, 0x1000, memPhyMap);
  if (gcc && memPhy) {
    uint32_t gdsc = rd32 (gcc, 0x004);
    uint32_t axi = rd32 (gcc, 0x018);
    uint32_t ahb = rd32 (gcc, 0x024);
    uint32_t txs = rd32 (gcc, 0x028);
    uint32_t rxs = rd32 (gcc, 0x02c);
    uint32_t unipro = rd32 (gcc, 0x068);
    uint32_t aux = rd32 (gcc, 0x0b0);
    uint32_t memGdsc = rd32 (memPhy, 0x000);
    printf ("UFS GCC: gdsc=%08x memphy=%08x axi=%08x ahb=%08x unipro=%08x tx=%08x rx=%08x aux=%08x\n",
            gdsc, memGdsc, axi, ahb, unipro, txs, rxs, aux);
    bool powered = (gdsc & 0x80000000U) != 0;
    bool busClks = !(axi & 0x80000000U) && (ahb & 1U) && (axi & 1U);
    if (powered && busClks) {
      uintptr_t hc = mapRo (0x01d84000ULL, 0x3000, hcMap);
      if (hc) {
        printf ("UFS HC : cap=%08x ver=%08x is=%08x hcs=%08x hce=%08x utrlba=%08x:%08x db=%08x rsr=%08x\n",
                rd32 (hc, 0x00), rd32 (hc, 0x08), rd32 (hc, 0x20),
                rd32 (hc, 0x30), rd32 (hc, 0x34),
                rd32 (hc, 0x54), rd32 (hc, 0x50),
                rd32 (hc, 0x58), rd32 (hc, 0x60));
      }
    } else {
      printf ("UFS HC : skipped (powered=%u busClks=%u)\n", powered ? 1U : 0U, busClks ? 1U : 0U);
    }
  } else {
    printf ("UFS GCC: map failed\n");
  }

  // 100% read-only Apps SMMU (0x15000000) full survey (all valid SMRs + bank 0 & top bank)
  uintptr_t smmu = mapRo (0x15000000ULL, 0xd0000, smmuMap);
  if (smmu) {
    uint32_t scr0 = rd32 (smmu, 0x00), idr0 = rd32 (smmu, 0x20), idr1 = rd32 (smmu, 0x24);
    uint32_t idr2 = rd32 (smmu, 0x28), gfsr = rd32 (smmu, 0x48);
    unsigned count = idr0 & 0xff;
    if (count > 128) count = 128;
    unsigned banks = idr1 & 0xff;
    unsigned pages = 1U << (((idr1 >> 28) & 7) + 1);
    unsigned valid = 0, match = 0xffff;
    uint32_t matchSmr = 0, matchS2cr = 0;
    for (unsigned idx = 0; idx < count; ++idx) {
      uint32_t smr = rd32 (smmu, 0x800 + 4 * idx);
      uint32_t s2cr = rd32 (smmu, 0xc00 + 4 * idx);
      if (smr & 0x80000000U) {
        valid++;
        printf ("  SMMU_SMR[%u]: smr=%08x s2cr=%08x\n", idx, smr, s2cr);
        uint32_t mask = (smr >> 16) & 0x7fffU;
        if (match == 0xffff && (((smr ^ 0x60U) & 0x7fffU) & ~mask) == 0) {
          match = idx;
          matchSmr = smr;
          matchS2cr = s2cr;
        }
      }
    }
    printf ("SMMU   : scr0=%08x idr0=%08x idr1=%08x idr2=%08x gfsr=%08x nsmr=%u valid=%u banks=%u pages=%u\n",
            scr0, idr0, idr1, idr2, gfsr, count, valid, banks, pages);
    printf ("SMMU60 : match=%x smr=%08x s2cr=%08x\n", match, matchSmr, matchS2cr);
    if (pages <= 128 && banks >= 2 && (pages + banks) * 4096 <= 0xd0000) {
      unsigned last = banks - 1;
      printf ("SMMU_CB0   : cbar=%08x cba2r=%08x sctlr=%08x fsr=%08x\n",
              rd32 (smmu, 0x1000), rd32 (smmu, 0x1800),
              rd32 (smmu, (pages + 0) * 4096), rd32 (smmu, (pages + 0) * 4096 + 0x58));
      printf ("SMMU_CB[%u]: cbar=%08x cba2r=%08x sctlr=%08x fsr=%08x\n",
              last, rd32 (smmu, 0x1000 + 4 * last), rd32 (smmu, 0x1800 + 4 * last),
              rd32 (smmu, (pages + last) * 4096), rd32 (smmu, (pages + last) * 4096 + 0x58));
    }
  } else {
    printf ("SMMU   : map failed\n");
  }
  printf ("============================================================\n");
  unsigned doReset = 0;
  if (PE_parse_boot_argn ("ramoops_reset", &doReset, sizeof (doReset)) && doReset != 0) {
    IOSleep (1000);
    printf ("[TB321FU] Triggering PSCI warm reset for ramoops capture...\n");
    IOSleep (200);
    tb321fu_warm_reset ();
  }
  thread_terminate (current_thread ());
}

bool Tb321fuStage3A::start (IOService *provider)
{
  unsigned enable = 0;
  PE_parse_boot_argn ("tb321fu-stage3a", &enable, sizeof (enable));
  if (enable == 0) return false;
  if (!IOService::start (provider)) return false;
  thread_t th = nullptr;
  if (kernel_thread_start (&Tb321fuStage3A::reportThread, this, &th) == KERN_SUCCESS) {
    thread_deallocate (th);
  }
  return true;
}
