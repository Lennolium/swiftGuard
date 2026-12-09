//! Fuzz request decoding and round-trips.

#![no_main]

use libfuzzer_sys::fuzz_target;

fuzz_target!(|data: &[u8]| swiftguardhelper::fuzzing::request(data));
