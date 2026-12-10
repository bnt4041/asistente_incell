import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "dev.asistente.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "dev.asistente.app"
        minSdk = 26
        targetSdk = 35
        // Sube versionCode en cada versión que quieras ofrecer: la app instalada se actualiza si el del PC es mayor.
        versionCode = 14
        versionName = "0.5.6"
    }

    // Firma con el certificado de android/signing (fuera de git). Sin él (otro equipo) se usa la firma de
    // depuración de Android y la app no se podrá actualizar sobre una instalada con el certificado propio.
    val signingProps = Properties().apply {
        val file = rootProject.file("signing/keystore.properties")
        if (file.exists()) file.inputStream().use { load(it) }
    }
    val ownSigning = if (signingProps.isNotEmpty()) {
        signingConfigs.create("asistente") {
            storeFile = rootProject.file(signingProps.getProperty("storeFile"))
            storePassword = signingProps.getProperty("storePassword")
            keyAlias = signingProps.getProperty("keyAlias")
            keyPassword = signingProps.getProperty("keyPassword")
        }
    } else null

    buildTypes {
        debug {
            ownSigning?.let { signingConfig = it }
        }
        release {
            isMinifyEnabled = false
            ownSigning?.let { signingConfig = it }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    buildFeatures {
        compose = true
    }
}

dependencies {
    implementation(platform("androidx.compose:compose-bom:2024.10.01"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.8.7")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.7")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    // Lector de QR propio (no depende de Google Play Services); gestiona él mismo el permiso de cámara.
    implementation("com.journeyapps:zxing-android-embedded:4.3.0")

    testImplementation("junit:junit:4.13.2")
    // En los tests de JVM el org.json de Android es un esqueleto vacío: se usa la implementación real.
    testImplementation("org.json:json:20240303")
}
