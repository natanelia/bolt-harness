//! Reject ambiguous object keys, excessive nesting and unreasonably wide
//! request objects before normal typed decoding. Frames are byte-bounded
//! by the adapter that owns each input stream.
use serde::{
    Deserialize, Deserializer,
    de::{self, DeserializeSeed, MapAccess, SeqAccess, Visitor},
};
use std::{collections::BTreeSet, fmt};

struct Scan(u8);

impl<'de> DeserializeSeed<'de> for Scan {
    type Value = ();
    fn deserialize<D: Deserializer<'de>>(self, d: D) -> Result<(), D::Error> {
        if self.0 > 32 {
            return Err(de::Error::custom("JSON exceeds the nesting limit"));
        }
        d.deserialize_any(self)
    }
}
impl<'de> Visitor<'de> for Scan {
    type Value = ();
    fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
        f.write_str("bounded unambiguous JSON")
    }
    fn visit_unit<E: de::Error>(self) -> Result<(), E> {
        Ok(())
    }
    fn visit_bool<E: de::Error>(self, _: bool) -> Result<(), E> {
        Ok(())
    }
    fn visit_i64<E: de::Error>(self, _: i64) -> Result<(), E> {
        Ok(())
    }
    fn visit_u64<E: de::Error>(self, _: u64) -> Result<(), E> {
        Ok(())
    }
    fn visit_f64<E: de::Error>(self, _: f64) -> Result<(), E> {
        Ok(())
    }
    fn visit_str<E: de::Error>(self, _: &str) -> Result<(), E> {
        Ok(())
    }
    fn visit_seq<A: SeqAccess<'de>>(self, mut seq: A) -> Result<(), A::Error> {
        let mut count = 0;
        while seq.next_element_seed(Scan(self.0 + 1))?.is_some() {
            count += 1;
            if count > 2048 {
                return Err(de::Error::custom("JSON array exceeds its item limit"));
            }
        }
        Ok(())
    }
    fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<(), A::Error> {
        let mut keys = BTreeSet::new();
        while let Some(key) = map.next_key::<String>()? {
            if key.len() > 512 || keys.len() >= 256 || !keys.insert(key) {
                return Err(de::Error::custom("duplicate or oversized object member"));
            }
            map.next_value_seed(Scan(self.0 + 1))?;
        }
        Ok(())
    }
}
pub fn parse<'de, T: Deserialize<'de>>(bytes: &'de [u8]) -> serde_json::Result<T> {
    let mut scanner = serde_json::Deserializer::from_slice(bytes);
    Scan(0).deserialize(&mut scanner)?;
    scanner.end()?;
    serde_json::from_slice(bytes)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::Value;
    #[test]
    fn duplicate_names_escape_equivalence_and_nested_objects() {
        for bytes in [
            br#"{"op":"inspect","op":"change"}"#.as_slice(),
            br#"{"data":[{"a":true,"\u0061":false}]}"#,
            br#"{"ok":true}{}"#,
            br#"{"a":1"#,
        ] {
            assert!(parse::<Value>(bytes).is_err());
        }
        let nested = format!("{}0{}", "[".repeat(33), "]".repeat(33));
        assert!(parse::<Value>(nested.as_bytes()).is_err());
        assert!(parse::<Value>(br#"{"a":[null,1,-2,true,0.2,"b",{"a":"c"}]}"#).is_ok());
    }
}
