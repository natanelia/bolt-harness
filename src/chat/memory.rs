//! Ephemeral state for one conversation. The saved grant identifies the
//! project object, principal, model, endpoint and policy as well as a fresh
//! generation. The controller revalidates actual rights on every dispatch.
#[derive(Default)]
pub(crate) struct Memory {
    grant: Option<Vec<u8>>,
    pub(crate) cache: Option<String>,
}

impl Memory {
    pub(super) fn grant(&self) -> Option<&[u8]> {
        self.grant.as_deref()
    }

    /// Only a change requested in this chat may carry a prefix forward.
    /// Never bridge a revocation, regrant from another client or route change.
    pub(super) fn observe(&mut self, observed: Option<&[u8]>, approved: Option<&[u8]>) {
        if self.grant() != observed || observed.is_none() || approved.is_none() {
            *self = Self::default();
        }
        if self.grant() != approved {
            self.grant = approved.map(<[u8]>::to_vec);
        }
    }

    pub(super) fn forget(&mut self) {
        let grant = self.grant.take();
        *self = Self {
            grant,
            ..Self::default()
        };
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn intentional_switch_preserves_namespace_but_lost_authority_rotates_it() {
        let mut m = Memory::default();
        m.observe(None, Some(b"first"));
        m.cache = Some("one".into());
        m.observe(Some(b"first"), Some(b"second"));
        m.observe(Some(b"second"), Some(b"second"));
        assert_eq!(m.cache.as_deref(), Some("one"));
        m.observe(Some(b"other"), Some(b"other"));
        assert_eq!(m.cache, None);
        m.cache = Some("two".into());
        m.observe(None, Some(b"fresh"));
        assert_eq!(m.cache, None);
        m.cache = Some("three".into());
        m.forget();
        assert_eq!(m.grant(), Some(b"fresh".as_slice()));
        assert_eq!(m.cache, None);
    }
}
