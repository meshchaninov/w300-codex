ENTRY(codex_at_entry)
SECTIONS {
  . = 0x4567c300;
  .text : { *(.text.entry) *(.text*) *(.rodata*) }
  .forbidden : { *(.data*) *(.bss*) *(COMMON) }
  ASSERT(SIZEOF(.forbidden) == 0, "Probe must have no mutable static state")
  /DISCARD/ : { *(.comment) *(.ARM.attributes) *(.ARM.exidx*) }
}
