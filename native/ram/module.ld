ENTRY(module_entry)
SECTIONS {
 . = 0;
 .image : { *(.text.module_entry) *(.text*) *(.rodata*) . = ALIGN(4); }
 .forbidden : { *(.data*) *(.bss*) *(COMMON) }
 ASSERT(SIZEOF(.forbidden)==0,"Mutable globals forbidden: use module state")
 ASSERT(SIZEOF(.image)<=16384,"RAM module too large")
 /DISCARD/ : { *(.comment) *(.ARM.attributes) *(.ARM.exidx*) }
}
