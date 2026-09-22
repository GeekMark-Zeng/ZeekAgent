use font_kit::source::SystemSource;

#[tokio::test]
#[ignore = "Requires an installed desktop font collection."]
async fn returns_native_installed_font_families_in_deduplicated_order() {
    let mut expected = SystemSource::new().all_families().unwrap();
    expected.retain(|family| !family.trim().is_empty());
    expected.sort_by_cached_key(|family| (family.to_lowercase(), family.clone()));
    expected.dedup_by(|right, left| right.to_lowercase() == left.to_lowercase());

    let response = studio_client::system_fonts::list().await.unwrap();
    assert_eq!(response.status, 200);
    let families: Vec<String> = serde_json::from_value(response.data["families"].clone()).unwrap();
    assert!(!families.is_empty());
    assert_eq!(families, expected);
    assert!(
        families
            .windows(2)
            .all(|pair| pair[0].to_lowercase() < pair[1].to_lowercase())
    );
    println!("Installed font families: {}", families.len());
    println!(
        "Installed families: {}",
        serde_json::to_string(&families).unwrap()
    );
}
