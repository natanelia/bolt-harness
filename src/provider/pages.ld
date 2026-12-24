/* Linux ELF demand paging. Collect provider functions before the default
   .text wildcard scatters them among controller code. Never KEEP dead code.
   Match Rust v0 and legacy names as well as the native ring objects. */
SECTIONS {
  .bolt_network ALIGN(4096) : {
    *(.text.*7chatgpt* .text.*7bedrock* .text.*8provider5https*)
    *(.text.*6rustls* .text.*4ureq* .text.*10ureq_proto* .text.*6webpki*)
    *(.text.*4ring[0-9]* .text.*ring_core* .text.*rustls_pki_types*)
  }
}
INSERT BEFORE .text;
