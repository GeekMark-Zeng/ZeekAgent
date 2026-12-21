//! Signing uses the AWS HTTP signer and the RSA implementation in ring.
use std::time::SystemTime;

use aws_credential_types::Credentials;
use aws_sigv4::http_request::{SignableBody, SignableRequest, SigningSettings, sign};
use aws_sigv4::sign::v4;
use base64::{
    Engine,
    engine::general_purpose::{STANDARD, URL_SAFE_NO_PAD},
};
use pkcs8::{EncryptedPrivateKeyInfo, der::SecretDocument};
use reqwest::header::HeaderMap;
use ring::{
    rand::SystemRandom,
    signature::{RSA_PKCS1_SHA256, RsaKeyPair},
};
use serde_json::{Value, json};
use url::{Position, Url};
use zeroize::Zeroizing;

use super::{Result, field, protected, unavailable};

pub struct Request {
    pub method: &'static str,
    pub target: Url,
    pub digest: [u8; 32],
    pub length: usize,
}

fn rsa(value: &Value, message: &[u8]) -> Result<Vec<u8>> {
    let raw = field(value, "private_key")?;
    if raw.len() > 65_536 {
        return Err(unavailable());
    }
    let (label, document) = SecretDocument::from_pem(raw).map_err(|_| unavailable())?;
    let key = match label {
        "PRIVATE KEY" => RsaKeyPair::from_pkcs8(document.as_bytes()),
        "RSA PRIVATE KEY" => RsaKeyPair::from_der(document.as_bytes()),
        "ENCRYPTED PRIVATE KEY" => {
            let passphrase = field(value, "pass_phrase")?;
            let encrypted = EncryptedPrivateKeyInfo::try_from(document.as_bytes())
                .map_err(|_| unavailable())?;
            let plain = encrypted.decrypt(passphrase).map_err(|_| unavailable())?;
            RsaKeyPair::from_pkcs8(plain.as_bytes())
        }
        _ => return Err(unavailable()),
    }
    .map_err(|_| unavailable())?;
    let mut signature = vec![0; key.public().modulus_len()];
    key.sign(
        &RSA_PKCS1_SHA256,
        &SystemRandom::new(),
        message,
        &mut signature,
    )
    .map_err(|_| unavailable())?;
    Ok(signature)
}

pub fn google_assertion(value: &Value, issuer: &str) -> Result<Zeroizing<String>> {
    if field(value, "token_uri")? != issuer || field(value, "type")? != "service_account" {
        return Err(unavailable());
    }
    let now = time::OffsetDateTime::now_utc().unix_timestamp();
    let mut header = json!({"alg":"RS256","typ":"JWT"});
    if let Some(key) = value.get("private_key_id") {
        if !key.is_string() {
            return Err(unavailable());
        }
        header["kid"] = key.clone();
    }
    let claims = json!({
        "iss":field(value,"client_email")?,"aud":issuer,"scope":"https://www.googleapis.com/auth/cloud-platform",
        "iat":now,"exp":now+3600,
    });
    let mut jwt = Zeroizing::new(format!(
        "{}.{}",
        URL_SAFE_NO_PAD.encode(header.to_string()),
        URL_SAFE_NO_PAD.encode(claims.to_string())
    ));
    let signature = rsa(value, jwt.as_bytes())?;
    jwt.push('.');
    URL_SAFE_NO_PAD.encode_string(signature, &mut jwt);
    Ok(jwt)
}

pub fn aws(request: &Request, region: &str, value: &Value) -> Result<HeaderMap> {
    let session = value
        .get("session_token")
        .filter(|v| !v.is_null())
        .map(|_| field(value, "session_token").map(String::from))
        .transpose()?;
    let credentials = Credentials::new(
        field(value, "access_key_id")?,
        field(value, "secret_access_key")?,
        session,
        None,
        "zeekagent",
    );
    let identity = credentials.into();
    let params = v4::SigningParams::builder()
        .identity(&identity)
        .region(region)
        .name("bedrock")
        .time(SystemTime::now())
        .settings(SigningSettings::default())
        .build()
        .map_err(|_| unavailable())?
        .into();
    let digest = format!(
        "{:x}",
        sha2::digest::Output::<sha2::Sha256>::from(request.digest)
    );
    let target = SignableRequest::new(
        request.method,
        request.target.as_str(),
        [("content-type", "application/json")].into_iter(),
        SignableBody::Precomputed(digest),
    )
    .map_err(|_| unavailable())?;
    let (result, _) = sign(target, &params)
        .map_err(|_| unavailable())?
        .into_parts();
    if !result.params().is_empty() {
        return Err(unavailable());
    }
    let mut headers = HeaderMap::new();
    for (name, raw) in result.headers() {
        let key = match name {
            "authorization" => "authorization",
            "x-amz-date" => "x-amz-date",
            "x-amz-content-sha256" => "x-amz-content-sha256",
            "x-amz-security-token" => "x-amz-security-token",
            _ => return Err(unavailable()),
        };
        headers.insert(key, protected(raw)?);
    }
    if !headers.contains_key("authorization") || !headers.contains_key("x-amz-date") {
        return Err(unavailable());
    }
    Ok(headers)
}

fn key_component<'a>(value: &'a Value, name: &str) -> Result<&'a str> {
    let token = field(value, name)?;
    if !token
        .bytes()
        .all(|b| b.is_ascii_alphanumeric() || b"._-:".contains(&b))
    {
        return Err(unavailable());
    }
    Ok(token)
}

pub fn oci(request: &Request, mode: &str, value: &Value) -> Result<HeaderMap> {
    if request.method != "POST" || request.target.query().is_some() {
        return Err(unavailable());
    }
    let key_id = match mode {
        "security_token" => Zeroizing::new(format!("ST\x24{}", key_component(value, "token")?)),
        "api_key" => Zeroizing::new(format!(
            "{}/{}/{}",
            key_component(value, "tenancy")?,
            key_component(value, "user")?,
            key_component(value, "fingerprint")?
        )),
        _ => return Err(unavailable()),
    };
    let host = &request.target[Position::BeforeHost..Position::AfterPort];
    let path = &request.target[Position::BeforePath..];
    let date = httpdate::fmt_http_date(SystemTime::now());
    let digest = STANDARD.encode(request.digest);
    let names = "date (request-target) host content-length content-type x-content-sha256";
    let canonical = format!(
        "date: {date}\n(request-target): post {path}\nhost: {host}\ncontent-length: {}\ncontent-type: application/json\nx-content-sha256: {digest}",
        request.length,
    );
    let signature = STANDARD.encode(rsa(value, canonical.as_bytes())?);
    let auth = Zeroizing::new(format!(
        "Signature version=\"1\",keyId=\"{}\",algorithm=\"rsa-sha256\",headers=\"{names}\",signature=\"{signature}\"",
        key_id.as_str()
    ));
    let mut headers = HeaderMap::new();
    for (key, value) in [
        ("authorization", auth.as_str()),
        ("date", &date),
        ("x-content-sha256", &digest),
        ("host", host),
    ] {
        headers.insert(key, protected(value)?);
    }
    headers.insert("content-length", protected(&request.length.to_string())?);
    Ok(headers)
}
