output "public_ip" {
  description = "Public address for SSH access; application services are not exposed here."
  value       = oci_core_instance.demo.public_ip
}

output "ssh_command" {
  description = "SSH command for the configured Ubuntu account."
  value       = "ssh ${var.ssh_user}@${oci_core_instance.demo.public_ip}"
}

output "instance_shape" {
  description = "Compute shape and limits configured by this example."
  value       = "VM.Standard.A1.Flex: 2 OCPUs, 12 GB RAM, 50 GB boot volume"
}
