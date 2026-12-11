//! A deliberately small HTTP/1.1 reader/writer for the sync API: one request per
//! connection, `Content-Length` bodies only, header and body size caps.

use std::io::{Read, Write};

pub const MAX_HEADER: usize = 16 * 1024;
/// A body up to this size is read before the token is checked (the API then answers 401);
/// a bigger one only with a known token, so a stranger on the LAN cannot make the PC
/// buffer megabytes.
pub const SMALL_BODY: usize = 16 * 1024;

#[derive(Debug)]
pub struct Request {
    pub method: String,
    pub path: String,
    pub bearer: Option<String>,
    pub body: Vec<u8>,
}

#[derive(Debug, PartialEq)]
pub enum ReadError {
    Closed,
    Bad(&'static str),
    TooLarge,
    /// a big body without a known token: refused before it is read
    Unauthorized,
}

/// Reads one request. `max_body(path)` caps the body per route; `allowed(path, bearer)`
/// must say yes before a body bigger than [SMALL_BODY] is read.
pub fn read_request<R: Read>(
    r: &mut R,
    max_body: impl Fn(&str) -> usize,
    allowed: impl Fn(&str, Option<&str>) -> bool,
) -> Result<Request, ReadError> {
    let mut buf = Vec::with_capacity(1024);
    let mut chunk = [0u8; 1024];
    let head_end = loop {
        if let Some(i) = find(&buf, b"\r\n\r\n") {
            break i;
        }
        if buf.len() > MAX_HEADER {
            return Err(ReadError::TooLarge);
        }
        let n = r.read(&mut chunk).map_err(|_| ReadError::Closed)?;
        if n == 0 {
            return Err(if buf.is_empty() {
                ReadError::Closed
            } else {
                ReadError::Bad("truncated header")
            });
        }
        buf.extend_from_slice(&chunk[..n]);
    };
    let head =
        std::str::from_utf8(&buf[..head_end]).map_err(|_| ReadError::Bad("header is not UTF-8"))?;
    let mut lines = head.split("\r\n");
    let mut first = lines.next().unwrap_or("").split(' ');
    let method = first.next().unwrap_or("").to_string();
    let path = first.next().unwrap_or("").to_string();
    if !matches!(method.as_str(), "GET" | "POST") || !path.starts_with('/') {
        return Err(ReadError::Bad("bad request line"));
    }
    let mut len = 0usize;
    let mut bearer = None;
    for l in lines {
        let Some((k, v)) = l.split_once(':') else {
            continue;
        };
        let (k, v) = (k.trim().to_ascii_lowercase(), v.trim());
        match k.as_str() {
            "content-length" => {
                len = v
                    .parse()
                    .map_err(|_| ReadError::Bad("bad content-length"))?
            }
            "transfer-encoding" => return Err(ReadError::Bad("chunked bodies are not supported")),
            "authorization" => {
                if let Some(t) = v.strip_prefix("Bearer ") {
                    bearer = Some(t.trim().to_string());
                }
            }
            _ => {}
        }
    }
    if len > max_body(&path) {
        return Err(ReadError::TooLarge);
    }
    if len > SMALL_BODY && !allowed(&path, bearer.as_deref()) {
        return Err(ReadError::Unauthorized);
    }
    let mut body = buf[head_end + 4..].to_vec();
    if body.len() > len {
        body.truncate(len);
    }
    while body.len() < len {
        let want = (len - body.len()).min(64 * 1024);
        let mut b = vec![0u8; want];
        let n = r.read(&mut b).map_err(|_| ReadError::Closed)?;
        if n == 0 {
            return Err(ReadError::Bad("truncated body"));
        }
        body.extend_from_slice(&b[..n]);
    }
    Ok(Request {
        method,
        path,
        bearer,
        body,
    })
}

fn find(h: &[u8], n: &[u8]) -> Option<usize> {
    h.windows(n.len()).position(|w| w == n)
}

pub fn reason(code: u16) -> &'static str {
    match code {
        200 => "OK",
        400 => "Bad Request",
        401 => "Unauthorized",
        403 => "Forbidden",
        404 => "Not Found",
        405 => "Method Not Allowed",
        409 => "Conflict",
        413 => "Payload Too Large",
        429 => "Too Many Requests",
        _ => "Internal Server Error",
    }
}

pub fn write_response<W: Write>(w: &mut W, code: u16, body: &[u8]) -> std::io::Result<()> {
    let head = format!(
        "HTTP/1.1 {code} {}\r\nContent-Type: application/json; charset=utf-8\r\nContent-Length: {}\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n",
        reason(code),
        body.len()
    );
    w.write_all(head.as_bytes())?;
    w.write_all(body)?;
    w.flush()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_a_post() {
        let raw = b"POST /v1/usage HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer abc\r\nContent-Length: 5\r\n\r\nhello";
        let r = read_request(&mut &raw[..], |_| 100, |_, _| true).unwrap();
        assert_eq!(
            (
                r.method.as_str(),
                r.path.as_str(),
                r.bearer.as_deref(),
                r.body.as_slice()
            ),
            ("POST", "/v1/usage", Some("abc"), &b"hello"[..])
        );
    }

    #[test]
    fn refuses_big_or_odd_requests() {
        let raw = b"POST /v1/notes HTTP/1.1\r\nContent-Length: 500\r\n\r\n";
        assert_eq!(
            read_request(&mut &raw[..], |_| 100, |_, _| true).unwrap_err(),
            ReadError::TooLarge
        );
        let raw = b"PUT / HTTP/1.1\r\n\r\n";
        assert!(matches!(
            read_request(&mut &raw[..], |_| 100, |_, _| true),
            Err(ReadError::Bad(_))
        ));
        let raw = b"POST / HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n";
        assert!(matches!(
            read_request(&mut &raw[..], |_| 100, |_, _| true),
            Err(ReadError::Bad(_))
        ));
        let raw = b"POST / HTTP/1.1\r\nContent-Length: 9\r\n\r\nshort";
        assert!(matches!(
            read_request(&mut &raw[..], |_| 100, |_, _| true),
            Err(ReadError::Bad(_))
        ));
        // a big body is read only with a known token
        let raw = format!(
            "POST /v1/notes HTTP/1.1\r\nContent-Length: {}\r\n\r\n",
            SMALL_BODY + 1
        );
        assert_eq!(
            read_request(&mut raw.as_bytes(), |_| 1 << 20, |_, b| b == Some("good")).unwrap_err(),
            ReadError::Unauthorized
        );
        let raw = format!(
            "POST /v1/notes HTTP/1.1\r\nAuthorization: Bearer good\r\nContent-Length: {}\r\n\r\n{}",
            SMALL_BODY + 1,
            "a".repeat(SMALL_BODY + 1)
        );
        assert!(read_request(&mut raw.as_bytes(), |_| 1 << 20, |_, b| b == Some("good")).is_ok());
        let big = vec![b'a'; MAX_HEADER + 10];
        assert_eq!(
            read_request(&mut &big[..], |_| 100, |_, _| true).unwrap_err(),
            ReadError::TooLarge
        );
    }
}
