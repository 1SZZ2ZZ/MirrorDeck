plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.yingchuang.cast"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.yingchuang.cast"
        minSdk = 29
        targetSdk = 34
        versionCode = 41
        versionName = "1.7.8"
    }

    // 签名配置必须先于 buildTypes 声明，Kotlin DSL 是即时求值的
    signingConfigs {
        create("release") {
            storeFile = rootProject.file("keystore/yingchuang.jks")
            storePassword = "yingchuang2026"
            keyAlias = "yingchuang"
            keyPassword = "yingchuang2026"
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("release")
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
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
        viewBinding = false
        buildConfig = true
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.camera:camera-camera2:1.3.4")
    implementation("androidx.camera:camera-lifecycle:1.3.4")
    implementation("androidx.camera:camera-view:1.3.4")
    implementation("com.google.zxing:core:3.5.2")
    implementation("com.journeyapps:zxing-android-embedded:4.3.0")
}
