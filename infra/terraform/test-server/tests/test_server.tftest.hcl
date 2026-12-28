# Plans against a mock AWS provider (no account or credentials), so CI can check the controls stay:
# an encrypted disk, IMDSv2, HTTPS from anywhere and SSH from one address only.
# Run: tofu init -backend=false && tofu test

mock_provider "aws" {
  mock_data "aws_vpc" {
    defaults = { id = "vpc-00000000000000001" }
  }
  mock_data "aws_subnets" {
    defaults = { ids = ["subnet-00000000000000001"] }
  }
  mock_data "aws_ami" {
    defaults = { id = "ami-00000000000000001" }
  }
}

variables {
  admin_cidr     = "203.0.113.7/32"
  ssh_public_key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleKeyForTestsOnly000000000000000000 test"
}

run "disk_encrypted_and_imdsv2" {
  command = plan

  assert {
    condition     = aws_instance.test_server.root_block_device[0].encrypted
    error_message = "The root disk must be encrypted."
  }

  assert {
    condition     = aws_instance.test_server.metadata_options[0].http_tokens == "required"
    error_message = "IMDSv2 must be required."
  }

  assert {
    condition     = aws_instance.test_server.metadata_options[0].http_put_response_hop_limit == 1
    error_message = "Containers must not reach the instance metadata."
  }
}

run "only_https_and_one_ssh_address" {
  command = plan

  assert {
    condition     = aws_vpc_security_group_ingress_rule.https.from_port == 443 && aws_vpc_security_group_ingress_rule.https.to_port == 443
    error_message = "Port 443 only for the public."
  }

  assert {
    condition     = aws_vpc_security_group_ingress_rule.ssh.cidr_ipv4 == "203.0.113.7/32" && aws_vpc_security_group_ingress_rule.ssh.from_port == 22
    error_message = "SSH only from admin_cidr."
  }
}

run "ssh_from_everywhere_is_refused" {
  command = plan

  variables {
    admin_cidr = "0.0.0.0/0"
  }

  expect_failures = [var.admin_cidr]
}

run "video_ports_stay_closed_by_default" {
  command = plan

  assert {
    condition     = length(aws_vpc_security_group_ingress_rule.video) == 0 && length(aws_vpc_security_group_egress_rule.video_media) == 0
    error_message = "Video ports must stay closed unless enable_video is set."
  }
}

run "video_opens_only_the_media_port_by_default" {
  command = plan

  variables {
    enable_video = true
  }

  assert {
    condition     = toset(keys(aws_vpc_security_group_ingress_rule.video)) == toset(["jvb_media"])
    error_message = "enable_video alone opens only Jitsi's media port: no TURN, and no 8443 behind Nginx."
  }

  assert {
    condition     = aws_vpc_security_group_ingress_rule.ssh.cidr_ipv4 == "203.0.113.7/32"
    error_message = "SSH stays limited to the administrator's address with video on."
  }
}

run "turn_and_8443_open_only_when_asked" {
  command = plan

  variables {
    enable_video       = true
    enable_turn        = true
    jitsi_behind_nginx = false
  }

  assert {
    condition     = toset(keys(aws_vpc_security_group_ingress_rule.video)) == toset(["jvb_media", "jitsi_web", "turn_udp", "turn_tcp", "turn_lane"])
    error_message = "TURN and 8443 open only with enable_turn and jitsi_behind_nginx = false."
  }

  assert {
    condition     = alltrue([for r in aws_vpc_security_group_ingress_rule.video : r.from_port >= 3478 && r.to_port <= 49200 && r.from_port != 22])
    error_message = "Video rules must never open SSH or a low port."
  }
}

run "turn_without_video_is_refused" {
  command = plan

  variables {
    enable_turn = true
  }

  expect_failures = [var.enable_turn]
}
