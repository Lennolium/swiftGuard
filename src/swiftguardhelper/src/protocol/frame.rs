use super::{FRAME_TIMEOUT, MAX_FRAME};
use crate::{Error, Result};
use rustix::event::{PollFd, PollFlags, Timespec, poll};
use std::io::{self, Read, Write};
use std::os::unix::net::UnixStream;
use std::time::{Duration, Instant};

/// Reject an expired absolute frame deadline.
fn remaining(deadline: Instant) -> io::Result<Duration> {
    deadline
        .checked_duration_since(Instant::now())
        .filter(|duration| !duration.is_zero())
        .ok_or_else(|| io::Error::new(io::ErrorKind::TimedOut, "frame deadline exceeded"))
}

/// Reads a length-prefixed bounded frame with idle and total deadlines.
///
/// # Errors
/// Returns an error on timeout, malformed length, EOF or socket failure.
pub fn read_frame(stream: &mut UnixStream, idle: Duration) -> Result<Vec<u8>> {
    stream.set_nonblocking(true)?;
    let mut prefix = [0; 4];
    read_until(stream, &mut prefix[..1], Instant::now() + idle)?;
    let deadline = Instant::now() + FRAME_TIMEOUT;
    read_until(stream, &mut prefix[1..], deadline)?;
    let size = u32::from_be_bytes(prefix) as usize;
    if size == 0 || size > MAX_FRAME {
        return Err(Error::Invalid);
    }
    let mut data = vec![0; size];
    read_until(stream, &mut data, deadline)?;
    Ok(data)
}

/// Read exactly the requested bytes without extending the absolute deadline.
fn read_until(stream: &mut UnixStream, mut buffer: &mut [u8], deadline: Instant) -> Result<()> {
    while !buffer.is_empty() {
        wait_ready(stream, PollFlags::IN, deadline)?;
        match stream.read(buffer) {
            Ok(0) => return Err(io::Error::from(io::ErrorKind::UnexpectedEof).into()),
            Ok(size) => buffer = &mut buffer[size..],
            Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
            Err(error) if error.kind() == io::ErrorKind::WouldBlock => continue,
            Err(error) => return Err(error.into()),
        }
    }
    remaining(deadline)?;
    Ok(())
}

/// Writes a length-prefixed bounded frame before its deadline.
///
/// # Errors
/// Returns an error for invalid size, timeout or socket failure.
pub fn write_frame(stream: &mut UnixStream, data: &[u8]) -> Result<()> {
    if data.is_empty() || data.len() > MAX_FRAME {
        return Err(Error::Invalid);
    }
    stream.set_nonblocking(true)?;
    let deadline = Instant::now() + FRAME_TIMEOUT;
    for bytes in [&(data.len() as u32).to_be_bytes()[..], data] {
        write_until(stream, bytes, deadline)?;
    }
    remaining(deadline)?;
    Ok(())
}

/// Write an entire buffer without extending the shared frame deadline.
fn write_until(stream: &mut UnixStream, mut bytes: &[u8], deadline: Instant) -> Result<()> {
    while !bytes.is_empty() {
        wait_ready(stream, PollFlags::OUT, deadline)?;
        match stream.write(bytes) {
            Ok(0) => return Err(io::Error::from(io::ErrorKind::WriteZero).into()),
            Ok(size) => bytes = &bytes[size..],
            Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
            Err(error) if error.kind() == io::ErrorKind::WouldBlock => continue,
            Err(error) => return Err(error.into()),
        }
    }
    Ok(())
}

/// Poll for socket readiness while preserving the original deadline.
fn wait_ready(stream: &UnixStream, events: PollFlags, deadline: Instant) -> Result<()> {
    loop {
        let timeout = poll_timeout(remaining(deadline)?);
        let mut descriptors = [PollFd::new(stream, events)];
        match poll(&mut descriptors, Some(&timeout)) {
            Ok(0) | Err(rustix::io::Errno::INTR) => continue,
            Ok(_) => {
                remaining(deadline)?;
                return Ok(());
            }
            Err(error) => return Err(io::Error::from(error).into()),
        }
    }
}

/// Add a millisecond to avoid rounding down; cap at the native poll limit.
fn poll_timeout(duration: Duration) -> Timespec {
    let millis = duration.as_millis().saturating_add(1).min(i32::MAX as u128) as i64;
    Timespec {
        tv_sec: millis / 1000,
        tv_nsec: ((millis % 1000) * 1_000_000) as _,
    }
}

#[cfg(test)]
#[path = "tests.rs"]
mod tests;
