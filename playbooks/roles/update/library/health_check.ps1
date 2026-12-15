#!powershell

# The same as health_check.py, for Windows: services, TCP ports and URLs, with retries.
#AnsibleRequires -CSharpUtil Ansible.Basic

$spec = @{
    options = @{
        checks = @{ type = 'list'; elements = 'dict'; default = @() }
        retries = @{ type = 'int'; default = 1 }
        delay = @{ type = 'int'; default = 5 }
        timeout = @{ type = 'int'; default = 10 }
    }
    supports_check_mode = $true
}
$module = [Ansible.Basic.AnsibleModule]::Create($args, $spec)
$required = @{ service = 'name'; tcp = 'port'; http = 'url' }

function Get-UrlProblem($Check, $Timeout) {
    $request = [System.Net.HttpWebRequest]::Create([string]$Check['url'])
    $request.Timeout = $request.ReadWriteTimeout = $Timeout * 1000
    if ($Check['validate_certs'] -eq $false) { $request.ServerCertificateValidationCallback = { $true } }
    $reply = $null
    try {
        try { $reply = $request.GetResponse() }
        catch [System.Net.WebException] {
            # An answer with an error is an answer.
            $reply = $_.Exception.Response
            if (-not $reply) { throw }
        }
        $status = [int]$reply.StatusCode
        $bad = if ($Check['status']) { $status -ne [int]$Check['status'] } else { $status -ge 400 }
        if ($bad) { return "$($Check['url']) answered $status" }
        if ($Check['contains']) {
            $reader = New-Object System.IO.StreamReader($reply.GetResponseStream())
            $buffer = New-Object char[] 1048576
            $text = New-Object string($buffer, 0, $reader.ReadBlock($buffer, 0, $buffer.Length))
            if (-not $text.Contains([string]$Check['contains'])) { return "$($Check['url']) does not contain: $($Check['contains'])" }
        }
    }
    finally { if ($reply) { $reply.Close() } }
}

# Always by ['name']: on a dictionary, .contains is one of its methods.
# Nothing if the check passes, otherwise what is wrong.
function Get-Problem($Check, $Timeout) {
    try {
        switch ($Check['type']) {
            'service' {
                $service = Get-Service -Name $Check['name'] -ErrorAction SilentlyContinue
                $state = if ($service) { ([string]$service.Status).ToLower() } else { 'unknown' }
                if ($state -ne 'running') { return "service $($Check['name']) is $state" }
            }
            'tcp' {
                $client = New-Object System.Net.Sockets.TcpClient
                $address = if ($Check['host']) { [string]$Check['host'] } else { '127.0.0.1' }
                try {
                    if (-not $client.ConnectAsync($address, [int]$Check['port']).Wait($Timeout * 1000)) { throw 'timed out' }
                }
                finally { $client.Close() }
            }
            'http' { return Get-UrlProblem $Check $Timeout }
        }
    }
    catch {
        $reason = $_.Exception
        while ($reason.InnerException) { $reason = $reason.InnerException }
        return "$($Check['type']) $($Check[$required[$Check['type']]]): $($reason.Message)"
    }
}

$checks = @($module.Params.checks)
foreach ($check in $checks) {
    if ($check['type'] -eq 'container') { $module.FailJson('Containers cannot be checked on Windows.') }
    if (-not $check['type'] -or -not $required[$check['type']] -or -not $check[$required[$check['type']]]) {
        $module.FailJson("Invalid check: $($check | ConvertTo-Json -Compress)")
    }
}
$retries = [math]::Max(1, $module.Params.retries)
$log = New-Object System.Collections.Generic.List[string]
for ($attempt = 1; $attempt -le $retries; $attempt++) {
    # All of them every time: they must be healthy at once.
    $problems = @($checks | ForEach-Object { Get-Problem $_ $module.Params.timeout } | Where-Object { $_ })
    if (-not $problems) { break }
    foreach ($text in $problems) { $log.Add("Attempt $attempt of ${retries}: $text") }
    if ($attempt -lt $retries) { Start-Sleep -Seconds $module.Params.delay }
}
if (-not $problems) {
    $log.Add($(if ($checks) { "$($checks.Count) checks passed." } else { 'No checks are configured for this host.' }))
}
$module.Result.stdout = $log -join "`n"
if ($problems) { $module.FailJson("Not healthy: $($problems -join '; ').") }
$module.ExitJson()
