# Enable TLS 1.2
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

# Function to create directory if it doesn't exist
function Create-DirectoryIfNotExists {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) {
        New-Item -ItemType Directory -Path $Path | Out-Null
    }
}

# Function to sanitize filename
function Get-SanitizedFilename {
    param([string]$Filename)
    $invalidChars = [IO.Path]::GetInvalidFileNameChars()
    return ($Filename.Split($invalidChars) -join '')
}

# Function to download file
function Download-File {
    param(
        [string]$Url,
        [string]$FilePath,
        [int]$MaxRetries = 3
    )

    # Disable progress bar for faster downloads
    $ProgressPreference = 'SilentlyContinue'

    $headers = @{
        "User-Agent" = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
    }
    $partPath = "$FilePath.part"

    for ($i = 1; $i -le $MaxRetries; $i++) {
        $completed = $false
        try {
            Write-Host "Download attempt $i of $MaxRetries..." -ForegroundColor Gray

            Remove-Item -LiteralPath $partPath -Force -ErrorAction SilentlyContinue
            # -TimeoutSec covers the whole transfer, so keep it generous for large files
            Invoke-WebRequest -Uri $Url -Headers $headers -UseBasicParsing -OutFile $partPath -TimeoutSec 300
            Move-Item -LiteralPath $partPath -Destination $FilePath -Force
            $completed = $true

            return $true
        }
        catch {
            Remove-Item -LiteralPath $partPath -Force -ErrorAction SilentlyContinue

            $status = 0
            if ($_.Exception.Response) {
                $status = [int]$_.Exception.Response.StatusCode
            }
            if ($status -and $status -ne 429 -and $status -lt 500) {
                Write-Host "Error downloading $Url : HTTP $status" -ForegroundColor Red
                return $false
            }

            Write-Host "Attempt $i failed: $($_.Exception.Message)" -ForegroundColor Yellow

            if ($i -eq $MaxRetries) {
                Write-Host "Error downloading $Url after $MaxRetries attempts: $_" -ForegroundColor Red
                return $false
            }

            # Wait before retrying (exponential backoff)
            $waitSeconds = [Math]::Pow(2, $i)
            Write-Host "Waiting $waitSeconds seconds before retry..." -ForegroundColor Yellow
            Start-Sleep -Seconds $waitSeconds
        }
        finally {
            if (-not $completed) {
                Remove-Item -LiteralPath $partPath -Force -ErrorAction SilentlyContinue
            }
        }
    }
    return $false
}

# Function to get album URLs
function Get-AlbumUrls {
    $baseUrl = 'https://zeldauniverse.net/media/music/'
    $baseUri = [System.Uri]$baseUrl
    try {
        $headers = @{
            "User-Agent" = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
        }

        Write-Host "Sending request to $baseUrl..."
        $response = Invoke-WebRequest -Uri $baseUrl -Headers $headers -UseBasicParsing -TimeoutSec 30
        Write-Host "Response received. Processing links..."

        $albumLinks = @()
        $seen = New-Object 'System.Collections.Generic.HashSet[string]'

        foreach ($link in $response.Links) {
            $href = $link.href
            if ([string]::IsNullOrWhiteSpace($href)) {
                continue
            }
            $resolvedUri = $null
            if (-not [System.Uri]::TryCreate($baseUri, $href.Trim(), [ref]$resolvedUri)) {
                continue
            }
            $url = $resolvedUri.GetLeftPart([System.UriPartial]::Query)
            $path = $resolvedUri.AbsolutePath
            if (
                $resolvedUri.Scheme -in @('http', 'https') -and
                $resolvedUri.Host -eq 'zeldauniverse.net' -and
                $path.StartsWith('/media/music/') -and
                $path.TrimEnd('/') -ne '/media/music' -and
                $path -notlike '*/feed/*' -and
                -not $path.EndsWith('/feed') -and
                $seen.Add($url)
            ) {
                Write-Host "Found album link: $url" -ForegroundColor Gray
                $albumLinks += $url
            }
        }

        if ($albumLinks.Count -eq 0) {
            Write-Host "No album links found. Response content:" -ForegroundColor Yellow
            Write-Host $response.Content
        }

        return $albumLinks
    }
    catch {
        Write-Host "Error getting album URLs: $_" -ForegroundColor Red
        Write-Host "Exception details: $($_.Exception.Message)" -ForegroundColor Red
        return @()
    }
}

# Function to process album page
function Get-MP3Links {
    param([string]$AlbumUrl)
    try {
        $pageUri = [System.Uri]$AlbumUrl
        $headers = @{
            "User-Agent" = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
        }
        $response = Invoke-WebRequest -Uri $AlbumUrl -Headers $headers -UseBasicParsing -TimeoutSec 30
        $mp3Links = @()
        $seen = New-Object 'System.Collections.Generic.HashSet[string]'

        foreach ($link in $response.Links) {
            $href = $link.href
            if ([string]::IsNullOrWhiteSpace($href)) {
                continue
            }
            $resolvedUri = $null
            if (-not [System.Uri]::TryCreate($pageUri, $href.Trim(), [ref]$resolvedUri)) {
                continue
            }
            $url = $resolvedUri.AbsoluteUri
            $path = $resolvedUri.AbsolutePath
            if (
                $resolvedUri.Scheme -in @('http', 'https') -and
                $resolvedUri.Host -eq 'zeldauniverse.s3.amazonaws.com' -and
                $path -like '*.mp3' -and
                $seen.Add($url)
            ) {
                $filename = [System.Uri]::UnescapeDataString(($path -split '/')[-1])
                $mp3Links += @{
                    Url = $url
                    Filename = $filename
                }
            }
        }
        return $mp3Links
    }
    catch {
        Write-Host "Error processing album page: $_" -ForegroundColor Red
        return @()
    }
}

# Create base directory
$baseDir = "zelda_music"
Create-DirectoryIfNotExists -Path $baseDir

# Get all album URLs
Write-Host "Getting album list..." -ForegroundColor Cyan
$albumUrls = @(Get-AlbumUrls)
Write-Host "Found $($albumUrls.Count) albums"

if ($albumUrls.Count -eq 0) {
    Write-Host "No albums found. Exiting..." -ForegroundColor Red
    exit 1
}

# Process each album
foreach ($albumUrl in $albumUrls) {
    # Get album name from URL
    $albumPath = ([System.Uri]$albumUrl).AbsolutePath.TrimEnd('/')
    $rawAlbum = [System.Uri]::UnescapeDataString(($albumPath -split '/')[-1])
    $albumName = (Get-Culture).TextInfo.ToTitleCase($rawAlbum.Replace('-', ' '))
    $safeAlbum = Get-SanitizedFilename -Filename $albumName
    if ([string]::IsNullOrEmpty($safeAlbum) -or $safeAlbum -eq '.' -or $safeAlbum -eq '..') {
        Write-Host "Skipping album with invalid name: $albumUrl" -ForegroundColor Yellow
        continue
    }
    Write-Host "`nProcessing album: $albumName" -ForegroundColor Cyan

    # Get MP3 links from album page
    $mp3Links = @(Get-MP3Links -AlbumUrl $albumUrl)
    Write-Host "Found $($mp3Links.Count) tracks"
    if ($mp3Links.Count -eq 0) {
        continue
    }

    # Create album directory
    $albumDir = Join-Path $baseDir $safeAlbum
    Create-DirectoryIfNotExists -Path $albumDir

    # Download each MP3
    foreach ($mp3 in $mp3Links) {
        $safeFilename = Get-SanitizedFilename -Filename $mp3.Filename
        if ([string]::IsNullOrEmpty($safeFilename) -or $safeFilename -eq '.' -or $safeFilename -eq '..') {
            Write-Host "Skipping track with invalid filename: $($mp3.Url)" -ForegroundColor Yellow
            continue
        }
        $filepath = Join-Path $albumDir $safeFilename

        if (-not (Test-Path -LiteralPath $filepath)) {
            Write-Host "Downloading: $($mp3.Filename)"
            if (Download-File -Url $mp3.Url -FilePath $filepath) {
                Write-Host "Successfully downloaded: $($mp3.Filename)" -ForegroundColor Green
            }
            else {
                Write-Host "Failed to download: $($mp3.Filename)" -ForegroundColor Red
            }
        }
        else {
            Write-Host "Skipping existing file: $($mp3.Filename)" -ForegroundColor Yellow
        }
    }
}

Write-Host "`nDownload complete!" -ForegroundColor Green
