//! Protocol harness for fixed issuers and signing inputs. No cloud transport or profile access.
use std::sync::OnceLock;

use base64::engine::general_purpose::URL_SAFE_NO_PAD;
use rsa::{
    RsaPrivateKey,
    pkcs1::EncodeRsaPublicKey,
    pkcs8::{EncodePrivateKey, LineEnding},
};

use super::*;
use serde_json::json;

fn pair() -> &'static RsaPrivateKey {
    static KEY: OnceLock<RsaPrivateKey> = OnceLock::new();
    KEY.get_or_init(|| RsaPrivateKey::new(&mut rand::rngs::OsRng, 2048).unwrap())
}

fn verify(body: &[u8], bytes: &[u8]) {
    let encoded = pair().to_public_key().to_pkcs1_der().unwrap();
    ring::signature::UnparsedPublicKey::new(
        &ring::signature::RSA_PKCS1_2048_8192_SHA256,
        encoded.as_bytes(),
    )
    .verify(body, bytes)
    .unwrap();
}

fn outgoing(target: &str) -> sign::Request {
    sign::Request {
        target: Url::parse(target).unwrap(),
        method: "POST",
        length: 2,
        digest: Sha256::digest(b"{}").into(),
    }
}

#[test]
fn oci_header_verifies_over_the_exact_target_content_length_and_body_digest() {
    let pem = pair().to_pkcs8_pem(LineEnding::LF).unwrap();
    let data = json!({"tenancy":"ocid1.tenant","user":"ocid1.user","fingerprint":"aa:bb",
        "private_key":pem.as_str()})
    .to_string();
    let config = json!({"oci":{"auth_mode":"api_key"}});
    let request = outgoing("https://models.example.test:8443/20231130/actions/chat");
    let Plan::Direct(headers) = prepare(request, &config, Some(&data)).unwrap() else {
        panic!()
    };
    let authorization = headers["authorization"].to_str().unwrap();
    assert!(authorization.contains("keyId=\"ocid1.tenant/ocid1.user/aa:bb\""));
    let signature = authorization
        .split_once("signature=\"")
        .unwrap()
        .1
        .trim_end_matches('"');
    let digest = STANDARD.encode(Sha256::digest(b"{}"));
    let date = headers["date"].to_str().unwrap();
    let raw = format!(
        "date: {date}\n(request-target): post /20231130/actions/chat\nhost: models.example.test:8443\ncontent-length: 2\ncontent-type: application/json\nx-content-sha256: {digest}"
    );
    verify(raw.as_bytes(), &STANDARD.decode(signature).unwrap());
    assert_eq!(headers["x-content-sha256"], digest);
    assert_eq!(headers["content-length"], "2");
    assert!(headers["authorization"].is_sensitive());
}

#[test]
fn google_assertion_targets_only_the_google_token_grant() {
    let pem = pair().to_pkcs8_pem(LineEnding::LF).unwrap();
    let source = json!({
        "type":"service_account","token_uri":GOOGLE,"client_email":"service@example.invalid",
        "private_key_id":"generated","private_key":pem.as_str()
    });
    let Plan::Exchange(grant) = google("google_service_account", &source).unwrap() else {
        panic!()
    };
    assert_eq!(grant.issuer.as_str(), GOOGLE);
    let fields = url::form_urlencoded::parse(grant.payload.as_ref().unwrap().as_bytes())
        .into_owned()
        .collect::<std::collections::BTreeMap<_, _>>();
    let (content, signature) = fields["assertion"].rsplit_once('.').unwrap();
    verify(
        content.as_bytes(),
        &URL_SAFE_NO_PAD.decode(signature).unwrap(),
    );
    let claims: Value = serde_json::from_slice(
        &URL_SAFE_NO_PAD
            .decode(content.split_once('.').unwrap().1)
            .unwrap(),
    )
    .unwrap();
    assert_eq!(claims["aud"], GOOGLE);
    assert_eq!(claims["iss"], "service@example.invalid");
    assert_eq!(
        claims["exp"].as_u64().unwrap() - claims["iat"].as_u64().unwrap(),
        3600
    );
}

#[test]
fn refresh_token_and_service_account_cannot_set_their_own_issuer() {
    for kind in ["service_account", "authorized_user"] {
        let value = json!({"type":kind,"token_uri":"https://example.invalid/token",
            "client_id":"example","client_secret":"test","refresh_token":"token"});
        assert!(google("google_adc", &value).is_err());
    }
}

#[test]
fn aws_session_token_is_signed_for_the_declared_region_and_service() {
    let source = json!({"access_key_id":"EXAMPLE","secret_access_key":"synthetic","session_token":"session"});
    let config = json!({"cloud_identity":{"mode":"aws_keys"},"bedrock":{"region":"us-east-1"}});
    let request =
        outgoing("https://bedrock-runtime.us-east-1.amazonaws.com/model/test/converse-stream");
    let Plan::Direct(headers) = prepare(request, &config, Some(&source.to_string())).unwrap()
    else {
        panic!()
    };
    let signature = headers["authorization"].to_str().unwrap();
    assert!(signature.starts_with("AWS4-HMAC-SHA256 Credential=EXAMPLE/"));
    assert!(signature.contains("/us-east-1/bedrock/aws4_request"));
    assert!(signature.contains("content-type;host;x-amz-date;x-amz-security-token"));
    assert_eq!(headers["x-amz-security-token"], "session");
    assert!(!signature.contains("synthetic"));
}

#[test]
fn azure_input_only_fills_the_tenant_segment_and_scope_in_a_fixed_grant() {
    let configured = json!({"cloud_identity":{"mode":"azure_client_secret","tenant_id":"tenant",
        "client_id":"client","scope":"https://cognitiveservices.azure.com/.default"}});
    let Plan::Exchange(grant) = prepare(
        outgoing("https://inference.example.test/"),
        &configured,
        Some("a&b#"),
    )
    .unwrap() else {
        panic!()
    };
    assert_eq!(
        grant.issuer.as_str(),
        "https://login.microsoftonline.com/tenant/oauth2/v2.0/token"
    );
    assert!(grant.payload.unwrap().contains("client_secret=a%26b%23"));
    for tenant in [".", "..", "a/b", "a%2Fb", "a#", "@host"] {
        let mut changed = configured.clone();
        changed["cloud_identity"]["tenant_id"] = json!(tenant);
        assert!(
            prepare(
                outgoing("https://inference.example.test/"),
                &changed,
                Some("synthetic")
            )
            .is_err()
        );
    }
}

#[test]
fn host_identity_requires_a_trusted_destination_and_does_not_fall_back_to_cli() {
    let options = json!({"client_id":"test"});
    let unrelated = Url::parse("https://example.invalid").unwrap();
    let azure_target = Url::parse("https://test.openai.azure.com").unwrap();
    assert!(azure(&options, "azure_managed_identity", "", &unrelated).is_err());
    assert!(azure(&options, "azure_cli", "", &azure_target).is_err());
    let Plan::Exchange(grant) =
        azure(&options, "azure_managed_identity", "", &azure_target).unwrap()
    else {
        panic!()
    };
    assert_eq!(grant.issuer.host_str(), Some("169.254.169.254"));
    assert_eq!(grant.headers["metadata"], "true");
    assert!(grant.payload.is_none());
}

#[test]
fn databricks_pat_must_name_the_actual_workspace() {
    let options = json!({"cloud_identity":{"mode":"databricks_profile"}});
    let source = json!({"host":"https://d.example.test","token":"user-pat"}).to_string();
    let Plan::Direct(headers) = prepare(
        outgoing("https://d.example.test/serving-endpoints/"),
        &options,
        Some(&source),
    )
    .unwrap() else {
        panic!()
    };
    assert_eq!(headers["authorization"], "Bearer user-pat");
    assert!(
        prepare(
            outgoing("https://d.example.test:8443/"),
            &options,
            Some(&source)
        )
        .is_err()
    );
}
